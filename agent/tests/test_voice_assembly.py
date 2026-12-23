"""
@file test_voice_assembly.py
@description 설정대로 조립한 음성 대화가 실제 말소리 감지 모델로 호출어가 든 말을 처음부터 넘기는지 확인합니다.
@module agent.tests.test_voice_assembly

소리 장치와 호출어 인식기만 가짜입니다. 마이크 어댑터, 말소리 감지(Silero VAD), 호출어 감지기,
듣기 상태, 음성 대화는 실제 코드입니다. 소리는 음성 합성기로 만든 "프라이데이, 불 켜 줘"입니다.
"""

import asyncio
import threading
import wave
from pathlib import Path

import pytest
from pydantic import SecretStr

from agent.settings import AgentSettings
from agent.tests.sound_fakes import FakeProgramVolumes, FakeStreams
from agent.tests.voice_fakes import FakeLink, until
from agent.voice import assembly
from agent.voice.assembly import (
    Voice,
    build_phrase_recognizer,
    build_sound_ducker,
    build_voice,
    build_wake_judge_rules,
    build_wake_probe_rules,
)
from agent.wake.silero_speech_detector import VAD_SAMPLE_RATE, WINDOW_SAMPLES
from agent.wake.wake_judge import HeardPhrase, WakeJudgeRules
from agent.wake.wake_phrase import DEFAULT_WAKE_FORMS
from agent.wake.whisper_phrase_recognizer import PhraseModelOptions
from shared.config.settings import (
    AgentAudioSettings,
    AgentBackendLinkSettings,
    AgentDisplaySettings,
    AgentPowerSettings,
    AgentScreenSettings,
    AgentStatusSettings,
    AgentVoiceSettings,
    AgentWakeSettings,
    AlarmSettings,
    AppSettings,
    BackendEndpointSettings,
    LoggingSettings,
    SchedulerAgentLinkSettings,
    ScreenAccessSettings,
    WebEndpointSettings,
)
from shared.domain.listening import WakeReadiness
from shared.domain.voice import ListeningState
from shared.protocol.host_control import NoArguments
from shared.protocol.host_link import (
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_START,
    KIND_VOICE_LISTENING,
    UtteranceAudio,
    VoiceListening,
)

_CALL_WAV = Path(__file__).parent / "data" / "call-ko-16k.wav"
_FRAME_BYTES = WINDOW_SAMPLES * 2
_TOKEN = SecretStr("t" * 40)


def _settings(*, is_audio_enabled: bool = True) -> AgentSettings:
    return AgentSettings(
        app=AppSettings(_env_file=None),
        logging=LoggingSettings(_env_file=None),
        backend_endpoint=BackendEndpointSettings(_env_file=None),
        backend_link=AgentBackendLinkSettings(token=_TOKEN, _env_file=None),
        voice=AgentVoiceSettings(_env_file=None),
        wake=AgentWakeSettings(tone_volume=0, _env_file=None),
        audio=AgentAudioSettings(enabled=is_audio_enabled, _env_file=None),
        power=AgentPowerSettings(_env_file=None),
        screen=AgentScreenSettings(_env_file=None),
        status=AgentStatusSettings(_env_file=None),
        scheduler_link=SchedulerAgentLinkSettings(token=_TOKEN, _env_file=None),
        alarm=AlarmSettings(_env_file=None),
        display=AgentDisplaySettings(_env_file=None),
        web_endpoint=WebEndpointSettings(_env_file=None),
        screen_access=ScreenAccessSettings(_env_file=None),
    )


class _Recognizer:
    """받은 소리의 길이를 적어 두고 정해 둔 글을 돌려주는 가짜 인식기."""

    def __init__(self, answer: str) -> None:
        self._answer = answer
        self.heard_seconds: list[float] = []

    def transcribe(self, audio: bytes, sample_rate: int, *, with_hint: bool = True) -> HeardPhrase:
        self.heard_seconds.append(len(audio) / (2 * sample_rate))
        return HeardPhrase(self._answer)


def _frames(*, lead_seconds: float, tail_seconds: float) -> list[bytes]:
    """조용함, 합성한 말, 조용함을 마이크의 토막으로 나눕니다."""
    with wave.open(str(_CALL_WAV)) as wav:
        speech = wav.readframes(wav.getnframes())
    lead = bytes(int(lead_seconds * VAD_SAMPLE_RATE) * 2)
    tail = bytes(int(tail_seconds * VAD_SAMPLE_RATE) * 2)
    audio = lead + speech + tail
    return [
        audio[start : start + _FRAME_BYTES]
        for start in range(0, len(audio) - _FRAME_BYTES + 1, _FRAME_BYTES)
    ]


async def _hear(voice: Voice, streams: FakeStreams, frames: list[bytes]) -> None:
    """마이크로 토막이 실제 속도보다 빠르게 들어온 것으로 합니다. 인식 스레드가 끼어들 틈은 둡니다."""
    await until(lambda: bool(streams.inputs))
    for frame in frames:
        streams.inputs[0].capture(frame)
        await asyncio.sleep(0.002)


def _peak(audio: bytes) -> float:
    """소리에서 가장 큰 표본의 크기."""
    return max(abs(value) for value in memoryview(audio).cast("h"))


def _sent_audio(link: FakeLink) -> bytes:
    return b"".join(
        payload.audio
        for payload in link.payloads(KIND_UTTERANCE_AUDIO)
        if isinstance(payload, UtteranceAudio)
    )


def test_voice_is_not_built_when_audio_is_turned_off() -> None:
    assert build_voice(_settings(is_audio_enabled=False), FakeLink(), streams=FakeStreams()) is None


def test_wake_settings_default_to_the_phrase_defaults() -> None:
    settings = _settings()

    rules = build_wake_probe_rules(settings.wake, settings.voice)

    # 호출어의 꼴은 설정과 코드의 기본값이 같아야 합니다.
    assert settings.wake.forms == DEFAULT_WAKE_FORMS
    assert rules.probe_seconds == 1.5
    assert rules.speech_start_seconds == settings.voice.speech_start_seconds


async def test_a_command_said_with_the_wake_word_is_sent_from_its_start() -> None:
    streams = FakeStreams()
    link = FakeLink()
    recognizer = _Recognizer("프라이데이, 불 켜 줘")
    # 넘긴 소리를 그대로 견주려고 반향 제거는 끕니다. 켠 채로는 아래의 시험이 봅니다.
    voice = build_voice(
        _settings(), link, streams=streams, recognizer=recognizer, build_engine=lambda: None
    )
    assert voice is not None
    frames = _frames(lead_seconds=0.5, tail_seconds=2.0)
    stop_event = asyncio.Event()
    task = asyncio.create_task(voice.session.run(stop_event))

    await _hear(voice, streams, frames)
    await until(lambda: KIND_UTTERANCE_END in link.kinds())
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)
    voice.close()

    # 1) 말의 첫머리(1.5초쯤)만 한 번 인식했습니다.
    assert len(recognizer.heard_seconds) == 1
    assert 1.4 < recognizer.heard_seconds[0] < 1.7

    # 2) 대기, 듣기, 대기의 차례로 알렸고, 말 하나를 끝까지 넘겼습니다.
    states = [
        payload.state
        for payload in link.payloads(KIND_VOICE_LISTENING)
        if isinstance(payload, VoiceListening)
    ]
    assert states == [ListeningState.STANDBY, ListeningState.LISTENING, ListeningState.STANDBY]
    assert link.kinds().count(KIND_UTTERANCE_START) == 1
    assert link.kinds().count(KIND_UTTERANCE_END) == 1

    # 3) 넘긴 소리에는 호출어가 든 말이 처음부터 끝까지 들어 있습니다(VR-03).
    with wave.open(str(_CALL_WAV)) as wav:
        speech = wav.readframes(wav.getnframes())
    sent = _sent_audio(link)
    whole_frames = len(speech) // _FRAME_BYTES * _FRAME_BYTES
    assert speech[:whole_frames] in sent or speech[_FRAME_BYTES:whole_frames] in sent
    assert streams.inputs[0].is_closed


async def test_the_command_still_gets_through_with_echo_cancellation() -> None:
    streams = FakeStreams()
    link = FakeLink()
    recognizer = _Recognizer("프라이데이, 불 켜 줘")
    # 반향 제거 엔진까지 실제 것입니다. 스피커는 조용합니다.
    voice = build_voice(_settings(), link, streams=streams, recognizer=recognizer)
    assert voice is not None
    stop_event = asyncio.Event()
    task = asyncio.create_task(voice.session.run(stop_event))

    await _hear(voice, streams, _frames(lead_seconds=0.5, tail_seconds=2.0))
    await until(lambda: KIND_UTTERANCE_END in link.kinds())
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)
    voice.close()

    # 반향 제거를 지난 소리로도 말소리를 알아채 첫머리를 인식하고, 말 하나를 넘깁니다.
    assert len(recognizer.heard_seconds) == 1
    assert link.kinds().count(KIND_UTTERANCE_START) == 1
    with wave.open(str(_CALL_WAV)) as wav:
        speech = wav.readframes(wav.getnframes())
    sent = _sent_audio(link)
    assert len(sent) >= len(speech)
    # 넘긴 소리의 크기는 원래 말소리와 비슷합니다(지워지지 않음).
    assert 0.7 < _peak(sent) / _peak(speech) < 1.3


async def test_other_speech_never_leaves_the_pc() -> None:
    streams = FakeStreams()
    link = FakeLink()
    voice = build_voice(_settings(), link, streams=streams, recognizer=_Recognizer("불 켜 줘"))
    assert voice is not None
    stop_event = asyncio.Event()
    task = asyncio.create_task(voice.session.run(stop_event))

    await _hear(voice, streams, _frames(lead_seconds=0.5, tail_seconds=1.5))
    stop_event.set()
    await asyncio.wait_for(task, timeout=2.0)
    voice.close()

    # 호출어로 시작하지 않은 말은 백엔드로 보내지 않습니다(NF-07).
    assert link.kinds() == [KIND_VOICE_LISTENING]


async def test_the_listening_settings_tell_when_the_wake_model_is_ready() -> None:
    held = threading.Event()

    class _SlowRecognizer(_Recognizer):
        """모델을 읽는 데 시간이 걸리는 인식기."""

        def transcribe(
            self, audio: bytes, sample_rate: int, *, with_hint: bool = True
        ) -> HeardPhrase:
            held.wait(timeout=2)
            return super().transcribe(audio, sample_rate, with_hint=with_hint)

    voice = build_voice(
        _settings(), FakeLink(), streams=FakeStreams(), recognizer=_SlowRecognizer("프라이데이")
    )
    assert voice is not None
    settings_control = voice.listening_settings

    # 처음 켜서 모델을 읽는 동안에는 설정 창과 첫 설정 화면에 준비 중이라고 알립니다.
    voice.wake_word.warm_up()
    preparing = await settings_control.status(NoArguments())
    held.set()
    await until(lambda: voice.wake_word.readiness is WakeReadiness.READY)
    ready = await settings_control.status(NoArguments())
    voice.close()

    assert preparing.wake_readiness is WakeReadiness.PREPARING
    assert ready.wake_readiness is WakeReadiness.READY


def test_the_ducker_is_built_only_when_other_volumes_can_be_handled(tmp_path: Path) -> None:
    audio = AgentAudioSettings(ducking_state_path=tmp_path / "ducked.json", _env_file=None)
    turned_off = AgentAudioSettings(ducking_enabled=False, _env_file=None)
    volumes = FakeProgramVolumes(music=0.8)

    # Windows가 아니면 음량을 다루는 구현이 없어 낮추지 않습니다(VR-17).
    assert build_sound_ducker(audio, lambda: None) is None

    # 설정으로 껐으면 꺼 둔 채로 만듭니다. 설정 창에서 켤 수 있습니다.
    built_off = build_sound_ducker(turned_off, lambda: volumes)
    built_on = build_sound_ducker(audio, lambda: volumes)
    assert built_off is not None and built_off.is_enabled is False
    assert built_on is not None and built_on.is_enabled is True


async def test_the_built_ducker_writes_its_record_where_the_settings_say(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / "ducked.json"
    audio = AgentAudioSettings(
        ducking_state_path=state_path, ducking_ratio=0.5, ducking_restore_seconds=0, _env_file=None
    )
    volumes = FakeProgramVolumes(music=0.8)
    ducker = build_sound_ducker(audio, lambda: volumes)
    assert ducker is not None

    ducker.speech_started()
    await until(lambda: volumes.levels["music"] == 0.4)
    assert state_path.exists()

    await ducker.aclose()
    assert volumes.levels["music"] == 0.8
    assert not state_path.exists()


def _built_model_name(monkeypatch: pytest.MonkeyPatch, wake: AgentWakeSettings) -> str:
    """조립한 인식기가 읽을 모델을 돌려줍니다. 인식기는 만들기만 하고 모델은 읽지 않습니다."""
    seen: list[PhraseModelOptions] = []
    monkeypatch.setattr(assembly, "WhisperPhraseRecognizer", seen.append)
    build_phrase_recognizer(wake)
    return seen[0].model


def test_recognizer_reads_the_wake_model_installed_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "runtime" / "wake-model" / "small"
    folder.mkdir(parents=True)
    (folder / "model.bin").write_bytes(b"")
    monkeypatch.setenv("FRIDAY_RUNTIME_DIR", str(tmp_path / "runtime"))

    assert _built_model_name(monkeypatch, AgentWakeSettings(model="small")) == str(folder)


def test_recognizer_downloads_the_named_model_without_a_bundled_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FRIDAY_RUNTIME_DIR", raising=False)

    assert _built_model_name(monkeypatch, AgentWakeSettings(model="small")) == "small"


def test_the_second_look_follows_the_wake_settings() -> None:
    wake = AgentWakeSettings(
        _env_file=None,
        doubt_no_speech_probability=0.5,
        confirm_similarity=0.7,
        unhinted_similarity=0.8,
    )

    assert build_wake_judge_rules(wake) == WakeJudgeRules(
        doubt_no_speech_probability=0.5, confirm_similarity=0.7, unhinted_similarity=0.8
    )
    # 기본값은 판정의 기본값과 같습니다.
    assert build_wake_judge_rules(AgentWakeSettings(_env_file=None)) == WakeJudgeRules()
