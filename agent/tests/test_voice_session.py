"""
@file test_voice_session.py
@description 호스트 에이전트의 음성 대화가 가짜 장치로 말을 넘기고, 받은 음성을 재생하고, 진행을 알리는지 확인합니다.
@module agent.tests.test_voice_session
"""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from pydantic import BaseModel

from agent.audio.sound_ducking import DuckedVolume, SoundDucker
from agent.audio.wake_tone import Tone
from agent.link.ports import LinkChannel
from agent.tests.sound_fakes import FakeDuckingMemory, FakeProgramVolumes
from agent.tests.voice_fakes import (
    FRAME_SECONDS,
    SAMPLE_RATE,
    SILENCE_FRAME,
    WAKE_FRAME,
    FakeLink,
    FakeMicrophone,
    FakeSpeaker,
    FakeSpeechDetector,
    FakeWakeWord,
    speech_frame,
    until,
)
from agent.voice.listening_control import ListeningControl
from agent.voice.voice_session import VoiceSession, build_listening_rules
from agent.wake.listening_state import ListeningRules
from shared.config.settings import AgentVoiceSettings
from shared.domain.voice import (
    AUDIO_CHUNK_MAX_BYTES,
    LevelSource,
    ListeningState,
    SpeechEndReason,
    UtteranceOutcome,
)
from shared.protocol.envelope import Envelope
from shared.protocol.host_audio import VoiceMuteArguments, VoiceMuteData
from shared.protocol.host_link import (
    KIND_AUDIO_LEVELS,
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_SPEECH_STOP,
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_CANCEL,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
    KIND_VOICE_LISTENING,
    AudioLevels,
    SpeechAudio,
    SpeechEnd,
    SpeechFinished,
    SpeechSegmentStarted,
    SpeechStop,
    UtteranceAudio,
    UtteranceResult,
    UtteranceStart,
    VoiceListening,
    pack_audio,
)
from shared.protocol.router import MessageRouter

# 시간 값은 토막(1/32초)의 배수로 둡니다.
_RULES = ListeningRules(
    follow_up_seconds=FRAME_SECONDS * 10,
    speech_start_seconds=FRAME_SECONDS * 2,
    speech_end_seconds=FRAME_SECONDS * 3,
    no_speech_seconds=FRAME_SECONDS * 10,
    max_utterance_seconds=FRAME_SECONDS * 20,
    pre_roll_seconds=FRAME_SECONDS * 2,
    barge_in_on_speech=True,
)
_LEVELS = frozenset({KIND_AUDIO_LEVELS})
# 측정값 간격(33ms) 하나만큼의 음성.
_PIECE = b"\x00\x10" * 528
_QUIET = SILENCE_FRAME
_SPEECH = speech_frame()


@dataclass
class _Voice:
    """음성 대화와 가짜들을 한데 묶은 테스트 도구."""

    session: VoiceSession
    link: FakeLink
    microphone: FakeMicrophone
    speaker: FakeSpeaker
    wake_word: FakeWakeWord
    speech_detector: FakeSpeechDetector
    router: MessageRouter[LinkChannel]

    async def deliver(self, kind: str, payload: BaseModel) -> None:
        """백엔드가 보낸 것처럼 메시지 하나를 처리기에 넘깁니다."""
        envelope = Envelope.decode(Envelope.wrap(kind, payload).encode())
        await self.router.dispatch(envelope, _NO_CHANNEL)

    async def deliver_speech(
        self,
        speech_id: str,
        *audio: bytes,
        has_failed: bool = False,
        follow_up_seconds: float | None = None,
    ) -> None:
        """문장마다 소리 하나씩인 말하기 하나를 끝 표시까지 보냅니다."""
        for segment, chunk in enumerate(audio):
            message = SpeechAudio(
                speech_id=speech_id,
                segment=segment,
                sample_rate=SAMPLE_RATE,
                audio=pack_audio(chunk),
                is_segment_end=True,
            )
            await self.deliver(KIND_SPEECH_AUDIO, message)
        end = SpeechEnd(
            speech_id=speech_id, has_failed=has_failed, follow_up_seconds=follow_up_seconds
        )
        await self.deliver(KIND_SPEECH_END, end)

    def listening(self) -> list[ListeningState]:
        """알린 듣기 상태를 차례대로 돌려줍니다."""
        return [
            payload.state
            for payload in self.link.payloads(KIND_VOICE_LISTENING)
            if isinstance(payload, VoiceListening)
        ]

    def finished(self) -> list[tuple[str, SpeechEndReason]]:
        """알린 재생의 끝을 차례대로 돌려줍니다."""
        return [
            (payload.speech_id, payload.reason)
            for payload in self.link.payloads(KIND_SPEECH_FINISHED)
            if isinstance(payload, SpeechFinished)
        ]


class _NoChannel:
    """처리기가 쓰지 않는 연결 자리를 채우는 것."""

    async def receive_text(self) -> str:
        raise NotImplementedError

    async def send_text(self, text: str) -> None:
        raise NotImplementedError


_NO_CHANNEL = _NoChannel()


@pytest.fixture
async def voice() -> AsyncIterator[_Voice]:
    link = FakeLink()
    microphone = FakeMicrophone()
    speaker = FakeSpeaker()
    wake_word = FakeWakeWord()
    speech_detector = FakeSpeechDetector()
    session = VoiceSession(
        link,
        microphone,
        speaker,
        wake_word,
        speech_detector,
        _RULES,
        device_retry_seconds=0.01,
    )
    router: MessageRouter[LinkChannel] = MessageRouter()
    session.register_handlers(router)

    stop_event = asyncio.Event()
    task = asyncio.create_task(session.run(stop_event))
    yield _Voice(session, link, microphone, speaker, wake_word, speech_detector, router)
    speaker.release()
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_reports_standby_once_connected(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET, _QUIET)

    assert voice.link.sent == [(KIND_VOICE_LISTENING, VoiceListening(state=ListeningState.STANDBY))]


async def test_wake_readiness_is_reported_and_reported_again_when_it_changes(
    voice: _Voice,
) -> None:
    # 처음 켰을 때 호출어 모델을 읽는 동안은 준비되지 않았다고 알립니다.
    voice.wake_word.is_ready = False
    await voice.microphone.hear(_QUIET, _QUIET)
    voice.wake_word.is_ready = True
    await voice.microphone.hear(_QUIET, _QUIET)

    assert voice.link.payloads(KIND_VOICE_LISTENING) == [
        VoiceListening(state=ListeningState.STANDBY, wake_ready=False),
        VoiceListening(state=ListeningState.STANDBY, wake_ready=True),
    ]


async def test_nothing_leaves_the_pc_before_the_wake_word(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET, _SPEECH, _SPEECH, _SPEECH, _QUIET, _QUIET, _QUIET)

    # 호출 전에는 말도, 소리 크기도 보내지 않습니다(NF-07).
    assert voice.link.kinds() == [KIND_VOICE_LISTENING]


async def test_wake_word_and_speech_become_one_utterance(voice: _Voice) -> None:
    first, second = speech_frame(1), speech_frame(2)

    await voice.microphone.hear(_QUIET, WAKE_FRAME, first, second, _QUIET, _QUIET, _QUIET)

    assert voice.link.kinds(skip=_LEVELS) == [
        KIND_VOICE_LISTENING,
        KIND_VOICE_LISTENING,
        KIND_UTTERANCE_START,
        *[KIND_UTTERANCE_AUDIO] * 5,
        KIND_UTTERANCE_END,
        KIND_VOICE_LISTENING,
    ]
    assert voice.listening() == [
        ListeningState.STANDBY,
        ListeningState.LISTENING,
        ListeningState.STANDBY,
    ]
    start = voice.link.payloads(KIND_UTTERANCE_START)[0]
    assert isinstance(start, UtteranceStart)
    assert start.sample_rate == SAMPLE_RATE
    # 호출어 다음 소리부터, 받은 그대로 넘깁니다.
    audio = [
        payload.audio
        for payload in voice.link.payloads(KIND_UTTERANCE_AUDIO)
        if isinstance(payload, UtteranceAudio)
    ]
    assert audio == [first, second, _QUIET, _QUIET, _QUIET]
    assert {
        payload.utterance_id
        for payload in voice.link.payloads(KIND_UTTERANCE_AUDIO)
        if isinstance(payload, UtteranceAudio)
    } == {start.utterance_id}


async def test_microphone_levels_are_sent_only_while_listening(voice: _Voice) -> None:
    await voice.microphone.hear(_SPEECH, _SPEECH, WAKE_FRAME, _SPEECH, _SPEECH, _SPEECH, _SPEECH)
    while_listening = voice.link.payloads(KIND_AUDIO_LEVELS)
    await voice.microphone.hear(_QUIET, _QUIET, _QUIET, _SPEECH, _SPEECH, _SPEECH, _SPEECH)

    # 토막 둘(62.5ms)마다 측정값 하나가 나옵니다. 말이 끝난 뒤의 소리는 재지 않습니다.
    assert len(while_listening) == 2
    assert all(
        isinstance(payload, AudioLevels) and payload.source is LevelSource.MICROPHONE
        for payload in while_listening
    )
    assert len(voice.link.payloads(KIND_AUDIO_LEVELS)) == 3


async def test_utterance_without_speech_is_cancelled(voice: _Voice) -> None:
    await voice.microphone.hear(WAKE_FRAME, *[_QUIET] * 10)

    assert voice.link.kinds(skip=_LEVELS)[-2:] == [KIND_UTTERANCE_CANCEL, KIND_VOICE_LISTENING]
    assert voice.session.listening_state is ListeningState.STANDBY


async def test_large_microphone_frames_are_split(voice: _Voice) -> None:
    large = b"\x01\x20" * (AUDIO_CHUNK_MAX_BYTES // 2 + 4000)

    await voice.microphone.hear(WAKE_FRAME, large)

    sizes = [
        len(payload.audio)
        for payload in voice.link.payloads(KIND_UTTERANCE_AUDIO)
        if isinstance(payload, UtteranceAudio)
    ]
    assert sizes == [AUDIO_CHUNK_MAX_BYTES, 8000]


async def test_speech_is_played_and_progress_is_reported(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    first, second = _PIECE, b"\x00\x20" * 528

    await voice.deliver_speech("s1", first, second)
    await until(lambda: bool(voice.finished()))

    assert voice.speaker.played_audio() == first + second
    # 후속 대기를 먼저 알리고 재생이 끝났음을 알립니다.
    assert voice.link.kinds(skip=_LEVELS) == [
        KIND_VOICE_LISTENING,
        KIND_SPEECH_SEGMENT_STARTED,
        KIND_SPEECH_SEGMENT_STARTED,
        KIND_VOICE_LISTENING,
        KIND_SPEECH_FINISHED,
    ]
    assert voice.link.payloads(KIND_SPEECH_SEGMENT_STARTED) == [
        SpeechSegmentStarted(speech_id="s1", segment=0),
        SpeechSegmentStarted(speech_id="s1", segment=1),
    ]
    assert voice.link.payloads(KIND_VOICE_LISTENING)[-1] == VoiceListening(
        state=ListeningState.FOLLOW_UP, follow_up_seconds=_RULES.follow_up_seconds
    )
    assert voice.finished() == [("s1", SpeechEndReason.COMPLETED)]
    levels = voice.link.payloads(KIND_AUDIO_LEVELS)
    assert len(levels) == 2
    assert all(
        isinstance(payload, AudioLevels) and payload.source is LevelSource.SPEAKER
        for payload in levels
    )


async def test_speech_that_waits_for_an_answer_sets_its_own_follow_up_time(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)

    # 승인을 묻는 말에는 백엔드가 대답을 기다릴 시간을 정해 줍니다.
    await voice.deliver_speech("s1", _PIECE, follow_up_seconds=90.0)
    await until(lambda: bool(voice.finished()))
    assert voice.link.payloads(KIND_VOICE_LISTENING)[-1] == VoiceListening(
        state=ListeningState.FOLLOW_UP, follow_up_seconds=90.0
    )

    # 그 시간은 그 말에만 씁니다.
    await voice.deliver_speech("s2", _PIECE)
    await until(lambda: len(voice.finished()) == 2)
    assert voice.link.payloads(KIND_VOICE_LISTENING)[-1] == VoiceListening(
        state=ListeningState.FOLLOW_UP, follow_up_seconds=_RULES.follow_up_seconds
    )


async def test_follow_up_speech_needs_no_wake_word(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    await voice.deliver_speech("s1", _PIECE)
    await until(lambda: bool(voice.finished()))
    voice.link.clear()
    first, second = speech_frame(1), speech_frame(2)

    await voice.microphone.hear(_QUIET, first, second, _QUIET, _QUIET, _QUIET)

    assert voice.link.kinds(skip=_LEVELS) == [
        KIND_VOICE_LISTENING,
        KIND_UTTERANCE_START,
        *[KIND_UTTERANCE_AUDIO] * 5,
        KIND_UTTERANCE_END,
        KIND_VOICE_LISTENING,
    ]
    audio = [
        payload.audio
        for payload in voice.link.payloads(KIND_UTTERANCE_AUDIO)
        if isinstance(payload, UtteranceAudio)
    ]
    assert audio[:2] == [first, second]


async def test_follow_up_closes_without_speech(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    await voice.deliver_speech("s1", _PIECE)
    await until(lambda: bool(voice.finished()))

    await voice.microphone.hear(*[_QUIET] * 10)
    await voice.microphone.hear(_SPEECH, _SPEECH, _SPEECH)

    assert voice.listening() == [
        ListeningState.STANDBY,
        ListeningState.FOLLOW_UP,
        ListeningState.STANDBY,
    ]
    assert voice.link.payloads(KIND_UTTERANCE_START) == []


async def test_speaking_over_friday_stops_playback_and_listens(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.speaker.hold()
    await voice.deliver_speech("s1", _PIECE * 3, _PIECE)
    await until(lambda: len(voice.speaker.played) == 1)
    voice.link.clear()

    await voice.microphone.hear(_SPEECH, _SPEECH)

    assert voice.speaker.stop_count == 1
    assert len(voice.speaker.played) == 1
    # 재생을 멈춘 까닭을 먼저 알리고 말을 넘기기 시작합니다(VO-05).
    assert voice.link.kinds(skip=_LEVELS) == [
        KIND_SPEECH_FINISHED,
        KIND_VOICE_LISTENING,
        KIND_UTTERANCE_START,
        KIND_UTTERANCE_AUDIO,
        KIND_UTTERANCE_AUDIO,
    ]
    assert voice.finished() == [("s1", SpeechEndReason.BARGE_IN)]
    assert voice.session.listening_state is ListeningState.LISTENING


async def test_stop_from_the_backend_silences_the_speaker(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.speaker.hold()
    await voice.deliver_speech("s1", _PIECE * 3)
    await until(lambda: len(voice.speaker.played) == 1)

    await voice.deliver(KIND_SPEECH_STOP, SpeechStop(speech_id="s1"))
    await voice.microphone.hear(_SPEECH, _SPEECH, _SPEECH)

    assert voice.speaker.stop_count == 1
    assert len(voice.speaker.played) == 1
    assert voice.finished() == [("s1", SpeechEndReason.STOPPED)]
    # 멈춘 뒤에는 후속 대기를 열지 않고, 말소리만으로는 듣기 시작하지 않습니다.
    assert voice.listening() == [ListeningState.STANDBY]
    assert voice.link.payloads(KIND_UTTERANCE_START) == []


async def test_stop_of_an_unknown_speech_is_ignored(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)

    await voice.deliver(KIND_SPEECH_STOP, SpeechStop(speech_id="nothing"))

    assert voice.finished() == []
    assert voice.speaker.stop_count == 0


async def test_failed_speech_opens_no_follow_up(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)

    await voice.deliver_speech("s1", _PIECE, has_failed=True)
    await until(lambda: bool(voice.finished()))

    # 받은 데까지는 다 냈으므로 끝났다고 알립니다. 그친 까닭은 백엔드가 압니다.
    assert voice.finished() == [("s1", SpeechEndReason.COMPLETED)]
    assert voice.listening() == [ListeningState.STANDBY]


async def test_utterance_result_needs_no_action(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)

    result = UtteranceResult(utterance_id="u1", outcome=UtteranceOutcome.IGNORED)
    await voice.deliver(KIND_UTTERANCE_RESULT, result)

    assert voice.link.kinds() == [KIND_VOICE_LISTENING]


async def test_hearing_only_the_call_name_starts_listening(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.link.clear()

    # 백엔드가 부르는 이름만 들었다고 하면 호출로 보고 그 뒤의 말을 듣습니다.
    result = UtteranceResult(utterance_id="u1", outcome=UtteranceOutcome.CALLED)
    await voice.deliver(KIND_UTTERANCE_RESULT, result)
    await voice.microphone.hear(_SPEECH)

    assert voice.link.kinds(skip=_LEVELS)[:2] == [KIND_VOICE_LISTENING, KIND_UTTERANCE_START]
    assert voice.session.listening_state is ListeningState.LISTENING


async def test_microphone_is_ignored_while_disconnected(voice: _Voice) -> None:
    voice.link.is_connected = False

    await voice.microphone.hear(WAKE_FRAME, _SPEECH, _SPEECH)

    assert voice.link.sent == []
    assert voice.wake_word.frame_count == 0
    assert voice.speech_detector.frame_count == 0


async def test_losing_the_backend_drops_the_utterance_and_playback(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.speaker.hold()
    await voice.deliver_speech("s1", _PIECE * 3)
    await until(lambda: len(voice.speaker.played) == 1)
    await voice.microphone.hear(WAKE_FRAME, _SPEECH)
    await voice.deliver_speech("s2", _PIECE * 3)
    await until(lambda: len(voice.speaker.played) == 2)

    # 연결이 끊깁니다.
    voice.link.is_connected = False
    await voice.microphone.hear(_SPEECH)
    voice.speaker.release()
    voice.link.clear()

    # 다시 연결되면 처음 상태를 알리고, 말소리만으로는 듣기 시작하지 않습니다.
    voice.link.is_connected = True
    await voice.microphone.hear(_SPEECH, _SPEECH, _SPEECH)

    assert voice.speaker.stop_count == 2
    assert len(voice.speaker.played) == 2
    assert voice.link.sent == [(KIND_VOICE_LISTENING, VoiceListening(state=ListeningState.STANDBY))]


async def test_muting_stops_feeding_the_detectors(voice: _Voice) -> None:
    await voice.microphone.hear(WAKE_FRAME, _SPEECH)
    heard = voice.wake_word.frame_count

    await voice.session.set_muted(True)
    await voice.microphone.hear(WAKE_FRAME, _SPEECH, _SPEECH)
    while_muted = voice.wake_word.frame_count
    await voice.session.set_muted(False)
    await voice.microphone.hear(WAKE_FRAME)

    assert while_muted == heard
    assert voice.listening() == [
        ListeningState.STANDBY,
        ListeningState.LISTENING,
        ListeningState.MUTED,
        ListeningState.STANDBY,
        ListeningState.LISTENING,
    ]
    assert len(voice.link.payloads(KIND_UTTERANCE_CANCEL)) == 1
    assert len(voice.link.payloads(KIND_UTTERANCE_START)) == 2


async def test_the_backend_can_mute_and_unmute_listening(voice: _Voice) -> None:
    control = ListeningControl(voice.session)

    muted = await control.set_muted(VoiceMuteArguments(is_muted=True))
    assert muted == VoiceMuteData(is_muted=True)
    assert voice.session.listening_state is ListeningState.MUTED

    unmuted = await control.set_muted(VoiceMuteArguments(is_muted=False))
    assert unmuted == VoiceMuteData(is_muted=False)
    assert voice.session.listening_state is not ListeningState.MUTED


async def test_microphone_failure_is_retried(voice: _Voice) -> None:
    voice.microphone.fail()

    await voice.microphone.hear(WAKE_FRAME, _SPEECH)

    assert voice.link.kinds(skip=_LEVELS) == [
        KIND_VOICE_LISTENING,
        KIND_VOICE_LISTENING,
        KIND_UTTERANCE_START,
        KIND_UTTERANCE_AUDIO,
    ]


async def test_stopping_the_session_silences_the_speaker() -> None:
    speaker = FakeSpeaker()
    session = VoiceSession(
        FakeLink(),
        FakeMicrophone(),
        speaker,
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
    )
    stop_event = asyncio.Event()
    task = asyncio.create_task(session.run(stop_event))
    await asyncio.sleep(0)

    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)

    assert speaker.stop_count == 1


def test_handlers_cover_every_voice_message_from_the_backend() -> None:
    session = VoiceSession(
        FakeLink(),
        FakeMicrophone(),
        FakeSpeaker(),
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
    )
    router: MessageRouter[LinkChannel] = MessageRouter()

    session.register_handlers(router)

    assert router.kinds == {
        KIND_SPEECH_AUDIO,
        KIND_SPEECH_END,
        KIND_SPEECH_STOP,
        KIND_UTTERANCE_RESULT,
    }


def test_rules_come_from_the_environment_settings() -> None:
    settings = AgentVoiceSettings(follow_up_seconds=3, barge_in_on_speech=False, _env_file=None)

    rules = build_listening_rules(settings)

    assert rules.follow_up_seconds == 3
    assert not rules.barge_in_on_speech
    assert rules.speech_end_seconds == settings.speech_end_seconds
    assert rules.max_utterance_seconds == settings.max_utterance_seconds


def test_the_end_of_speech_fits_the_speaker_unless_the_environment_turns_it_off() -> None:
    by_default = build_listening_rules(AgentVoiceSettings(_env_file=None))
    turned_off = build_listening_rules(AgentVoiceSettings(adapts_speech_end=False, _env_file=None))

    assert by_default.adapts_speech_end
    assert by_default.speech_end_max_seconds == 1.6
    assert not turned_off.adapts_speech_end


async def _session_with_tone() -> tuple[VoiceSession, FakeMicrophone, FakeSpeaker]:
    microphone = FakeMicrophone()
    speaker = FakeSpeaker()
    session = VoiceSession(
        FakeLink(),
        microphone,
        speaker,
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
        wake_tone=Tone(audio=b"ding", sample_rate=SAMPLE_RATE),
    )
    return session, microphone, speaker


async def test_a_call_alone_is_answered_with_the_tone() -> None:
    session, microphone, speaker = await _session_with_tone()
    stop_event = asyncio.Event()
    task = asyncio.create_task(session.run(stop_event))

    await microphone.hear(_QUIET, WAKE_FRAME, _QUIET)
    await until(lambda: bool(speaker.played))
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)

    # 호출만 했으면 듣고 있다는 응답음을 한 번 냅니다(VR-03).
    assert speaker.played == [(b"ding", SAMPLE_RATE)]


async def test_a_speech_the_backend_could_not_make_ends_with_the_failure_tone() -> None:
    link = FakeLink()
    microphone = FakeMicrophone()
    speaker = FakeSpeaker()
    session = VoiceSession(
        link,
        microphone,
        speaker,
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
        failure_tone=Tone(audio=b"dong", sample_rate=SAMPLE_RATE),
    )
    router: MessageRouter[LinkChannel] = MessageRouter()
    session.register_handlers(router)
    stop_event = asyncio.Event()
    task = asyncio.create_task(session.run(stop_event))

    # 백엔드가 첫 문장부터 음성을 만들지 못해, 소리 없이 끝 표시만 보냈습니다.
    end = SpeechEnd(speech_id="s1", has_failed=True, follow_up_seconds=None)
    await router.dispatch(
        Envelope.decode(Envelope.wrap(KIND_SPEECH_END, end).encode()), _NO_CHANNEL
    )
    await until(lambda: KIND_SPEECH_FINISHED in link.kinds())
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)

    # 말 대신 안내음을 내고(VR-18), 다 낸 뒤에 끝났다고 알립니다.
    assert speaker.played == [(b"dong", SAMPLE_RATE)]
    assert session.listening_state is ListeningState.STANDBY


async def test_calling_by_hotkey_starts_listening_without_the_wake_word(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.link.clear()

    await voice.session.call()
    await voice.microphone.hear(_SPEECH, _SPEECH)

    # 호출만 한 것과 같이 듣기로 바뀌고, 그 뒤의 소리부터 넘깁니다.
    assert voice.link.kinds(skip=_LEVELS)[:2] == [KIND_VOICE_LISTENING, KIND_UTTERANCE_START]
    assert voice.session.listening_state is ListeningState.LISTENING
    assert len(voice.link.payloads(KIND_UTTERANCE_AUDIO)) == 2


async def test_calling_while_muted_or_offline_does_nothing(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    await voice.session.set_muted(True)
    voice.link.clear()

    await voice.session.call()
    assert voice.link.sent == []

    await voice.session.set_muted(False)
    voice.link.is_connected = False
    await voice.session.call()
    assert voice.session.listening_state is ListeningState.STANDBY


async def test_emergency_stop_silences_the_speaker_and_drops_the_utterance(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.speaker.hold()
    await voice.deliver_speech("s1", _PIECE * 3)
    await until(lambda: len(voice.speaker.played) == 1)
    voice.link.clear()

    await voice.session.emergency_stop()

    assert voice.speaker.stop_count == 1
    assert voice.finished() == [("s1", SpeechEndReason.STOPPED)]
    # 멈춘 뒤에는 후속 대기를 열지 않습니다.
    await voice.microphone.hear(_SPEECH, _SPEECH, _SPEECH)
    assert voice.link.payloads(KIND_UTTERANCE_START) == []
    assert voice.session.listening_state is ListeningState.STANDBY


async def test_emergency_stop_while_listening_cancels_what_was_heard(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    await voice.microphone.hear(WAKE_FRAME)
    assert voice.session.listening_state is ListeningState.LISTENING
    voice.link.clear()

    await voice.session.emergency_stop()

    assert voice.link.kinds() == [KIND_UTTERANCE_CANCEL, KIND_VOICE_LISTENING]
    assert voice.listening() == [ListeningState.STANDBY]


async def test_emergency_stop_works_without_the_backend(voice: _Voice) -> None:
    await voice.microphone.hear(_QUIET)
    voice.speaker.hold()
    await voice.deliver_speech("s1", _PIECE * 3)
    await until(lambda: len(voice.speaker.played) == 1)
    voice.link.is_connected = False

    # 백엔드에 알리지 못해도 소리는 그 자리에서 끊깁니다(NF-11).
    await voice.session.emergency_stop()

    assert voice.speaker.stop_count == 1


async def test_other_programs_are_quieter_while_friday_speaks() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    memory = FakeDuckingMemory()
    link = FakeLink()
    speaker = FakeSpeaker()
    session = VoiceSession(
        link,
        FakeMicrophone(),
        speaker,
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
        ducker=SoundDucker(volumes, memory, ratio=0.25, restore_delay_seconds=0.01),
    )
    router: MessageRouter[LinkChannel] = MessageRouter()
    session.register_handlers(router)
    stop_event = asyncio.Event()
    task = asyncio.create_task(session.run(stop_event))
    voice = _Voice(
        session, link, FakeMicrophone(), speaker, FakeWakeWord(), FakeSpeechDetector(), router
    )

    # 1) 말하는 동안 음악의 음량을 낮추고(VR-17), 말이 끝나면 되돌립니다.
    speaker.hold()
    await voice.deliver_speech("s1", b"one")
    await until(lambda: volumes.levels["music"] == pytest.approx(0.2))
    speaker.release()
    await until(lambda: volumes.levels["music"] == pytest.approx(0.8))

    # 2) 말하는 도중에 에이전트가 내려가도 낮춘 음량을 남기지 않습니다.
    speaker.hold()
    await voice.deliver_speech("s2", b"two")
    await until(lambda: volumes.levels["music"] == pytest.approx(0.2))
    speaker.release()
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)

    assert volumes.levels["music"] == pytest.approx(0.8)
    assert memory.saved == {}


async def test_a_volume_left_lowered_last_time_is_restored_at_start() -> None:
    volumes = FakeProgramVolumes(music=0.2)
    memory = FakeDuckingMemory(music=DuckedVolume(original=0.8, lowered=0.2, at=time.time()))
    session = VoiceSession(
        FakeLink(),
        FakeMicrophone(),
        FakeSpeaker(),
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
        ducker=SoundDucker(volumes, memory, ratio=0.25, restore_delay_seconds=0.01),
    )
    stop_event = asyncio.Event()
    task = asyncio.create_task(session.run(stop_event))

    await until(lambda: volumes.levels["music"] == pytest.approx(0.8))
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)

    assert memory.saved == {}
