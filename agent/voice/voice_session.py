"""
@file voice_session.py
@description 음성 대화 — 마이크의 소리를 듣기 상태에 넘기고, 그 결과를 백엔드에 보내며, 받은 음성을 재생합니다.
@module agent.voice.voice_session

장치(마이크, 스피커), 감지기(호출어, 말소리), 백엔드 연결(IF-03)을 잇는 자리입니다.
무엇을 언제 할지는 듣기 상태 기계(`agent.wake.listening_state`)가 정하고, 여기서는 그대로 실행합니다.
"""

import asyncio
import logging
from typing import Protocol

from pydantic import BaseModel

from agent.audio.level_meter import Levels, LevelStream
from agent.audio.ports import AudioDeviceError, Microphone, Speaker
from agent.audio.sound_ducking import SoundDucker
from agent.audio.speech_player import SpeechPlayer
from agent.audio.wake_tone import Tone
from agent.link.ports import LinkChannel, LinkClosedError
from agent.wake.listening_state import (
    AcknowledgeWake,
    BeginUtterance,
    CancelUtterance,
    Effect,
    EndUtterance,
    ListeningMachine,
    ListeningRules,
    ReportState,
    SendAudio,
    StopPlayback,
)
from agent.wake.ports import SpeechDetector, WakeWordDetector
from shared.config.settings import AgentVoiceSettings
from shared.domain.voice import (
    AUDIO_CHUNK_MAX_BYTES,
    PCM_SAMPLE_BYTES,
    LevelSource,
    ListeningState,
    SpeechEndReason,
    UtteranceOutcome,
)
from shared.protocol.envelope import Envelope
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
    UtteranceCancel,
    UtteranceEnd,
    UtteranceResult,
    UtteranceStart,
    VoiceListening,
    pack_audio,
)
from shared.protocol.router import MessageRouter

logger = logging.getLogger(__name__)


def build_listening_rules(settings: AgentVoiceSettings) -> ListeningRules:
    """
    환경변수에서 읽은 설정으로 듣기 상태의 시간 값을 만듭니다.

    @param settings: 호스트 에이전트의 듣기 설정
    @returns: 듣기 상태 기계에 넘길 값
    """
    return ListeningRules(
        follow_up_seconds=settings.follow_up_seconds,
        speech_start_seconds=settings.speech_start_seconds,
        speech_end_seconds=settings.speech_end_seconds,
        no_speech_seconds=settings.no_speech_seconds,
        max_utterance_seconds=settings.max_utterance_seconds,
        pre_roll_seconds=settings.pre_roll_seconds,
        barge_in_on_speech=settings.barge_in_on_speech,
        adapts_speech_end=settings.adapts_speech_end,
        speech_end_max_seconds=settings.speech_end_max_seconds,
    )


class VoiceLink(Protocol):
    """음성 대화가 쓰는 백엔드 연결의 모양. `BackendLink`가 이 모양입니다."""

    @property
    def is_connected(self) -> bool:
        """백엔드가 자기소개를 받아들인 상태인지."""
        ...

    async def send(self, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> None:
        """
        백엔드로 메시지 하나를 보냅니다.

        @raises LinkClosedError: 연결이 없을 때
        """
        ...


class VoiceSession:
    """호스트 에이전트의 음성 대화."""

    def __init__(
        self,
        link: VoiceLink,
        microphone: Microphone,
        speaker: Speaker,
        wake_word: WakeWordDetector,
        speech_detector: SpeechDetector,
        rules: ListeningRules,
        *,
        device_retry_seconds: float,
        wake_tone: Tone | None = None,
        failure_tone: Tone | None = None,
        ducker: SoundDucker | None = None,
    ) -> None:
        """
        @param link: 백엔드 연결
        @param microphone: 마이크 입력
        @param speaker: 스피커 출력
        @param wake_word: 호출어 감지기
        @param speech_detector: 말소리 감지기
        @param rules: 듣기 상태를 정하는 시간 값과 선택
        @param device_retry_seconds: 마이크를 쓸 수 없을 때 다시 해 보기까지 기다리는 시간
        @param wake_tone: 호출만 했을 때 내는 응답음(VR-03). 없으면 내지 않습니다.
        @param failure_tone: 백엔드가 음성을 만들지 못했을 때 내는 안내음(VR-18). 없으면 내지 않습니다.
        @param ducker: 말하는 동안 다른 프로그램의 소리를 낮추는 처리기(VR-17). 없으면 낮추지 않습니다.
        """
        self._link = link
        self._microphone = microphone
        self._speaker = speaker
        self._wake_word = wake_word
        self._speech_detector = speech_detector
        self._device_retry_seconds = device_retry_seconds
        self._wake_tone = wake_tone
        # 내고 있는 응답음. 끝나면 스스로 빠집니다.
        self._tone_tasks: set[asyncio.Task[None]] = set()
        self._machine = ListeningMachine(rules)
        self._ducker = ducker
        self._player = SpeechPlayer(speaker, self, failure_tone=failure_tone, watcher=ducker)
        self._microphone_levels = LevelStream(microphone.sample_rate)
        self._was_connected = False
        # 소리를 내고 있는 말하기. 재생이 끝나거나 멈추면 None.
        self._playing_id: str | None = None
        # 백엔드가 말하기마다 따로 정해 준 후속 대기의 길이(승인을 묻는 말).
        self._follow_ups: dict[str, float] = {}
        # 백엔드에 마지막으로 알린 호출어 준비 여부. 바뀌면 듣기 상태와 함께 다시 알립니다.
        self._reported_wake_ready = wake_word.is_ready

    @property
    def listening_state(self) -> ListeningState:
        """지금의 듣기 상태."""
        return self._machine.state

    def register_handlers(self, router: MessageRouter[LinkChannel]) -> None:
        """
        백엔드가 보내는 음성 메시지의 처리기를 연결에 등록합니다.

        @param router: 백엔드 연결의 수신 처리기 등록부
        """
        router.register(KIND_SPEECH_AUDIO, SpeechAudio, self._on_speech_audio)
        router.register(KIND_SPEECH_END, SpeechEnd, self._on_speech_end)
        router.register(KIND_SPEECH_STOP, SpeechStop, self._on_speech_stop)
        router.register(KIND_UTTERANCE_RESULT, UtteranceResult, self._on_utterance_result)

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 듣고 재생합니다.

        @param stop_event: 켜지면 재생을 멈추고 돌아옵니다.
        """
        # 지난번에 낮춘 채로 꺼졌으면 다른 프로그램의 음량부터 되돌립니다(VR-17).
        if self._ducker is not None:
            await self._ducker.recover()

        tasks = [
            asyncio.create_task(self._capture_loop()),
            asyncio.create_task(self._player.run()),
            asyncio.create_task(stop_event.wait()),
        ]
        try:
            done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in [*tasks, *self._tone_tasks]:
                task.cancel()
            await asyncio.gather(*tasks, *self._tone_tasks, return_exceptions=True)
            await self._speaker.stop()
            # 말하다가 내려가도 낮춰 둔 음량을 남기지 않습니다.
            if self._ducker is not None:
                await self._ducker.aclose()

        for task in done:
            error = task.exception()
            if error is not None:
                raise error

    @property
    def follow_up_seconds(self) -> float:
        """대답한 뒤 호출어 없이 이어서 듣는 시간(초)."""
        return self._machine.follow_up_seconds

    def set_follow_up_seconds(self, seconds: float) -> None:
        """
        이어서 듣는 시간을 바꿉니다(설정 창, UI-06). 다음 대답부터 따릅니다.

        @param seconds: 새 시간(초). 0이면 이어서 듣지 않습니다.
        """
        self._machine.set_follow_up_seconds(seconds)

    @property
    def adapts_speech_end(self) -> bool:
        """말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮기는 중인지."""
        return self._machine.adapts_speech_end

    @property
    def speech_end_seconds(self) -> float:
        """지금 말 끝으로 보는 조용함의 길이(초)."""
        return self._machine.speech_end_seconds

    def set_adapts_speech_end(self, is_on: bool) -> None:
        """
        말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮길지를 바꿉니다. 다음 소리부터 따릅니다.

        @param is_on: 켜면 True. 끄면 환경변수의 길이로 돌아갑니다.
        """
        self._machine.set_adapts_speech_end(is_on)

    @property
    def is_wake_trial(self) -> bool:
        """호출 연습 중인지(첫 설정 화면). 호출어를 들어도 응답음만 내고 대기로 돌아갑니다."""
        return self._machine.is_wake_trial

    def set_wake_trial(self, is_on: bool) -> None:
        """
        호출 연습을 켜거나 끕니다. 백엔드가 첫 설정을 마치기 전에 켜고, 마치면 끕니다.

        @param is_on: 켜면 True
        """
        self._machine.set_wake_trial(is_on)

    async def set_muted(self, is_muted: bool) -> None:
        """
        음소거를 켜거나 끕니다(VO-08). 켜져 있는 동안은 마이크의 소리를 감지기에 넘기지 않습니다.

        @param is_muted: 켜면 True
        """
        self._reset_detectors()
        await self._apply(self._machine.set_muted(is_muted))

    async def call(self) -> None:
        """호출어 대신 눌러서 부릅니다(단축키, UI-19). 백엔드와 연결돼 있을 때만 듣기 시작합니다."""
        if not self._link.is_connected:
            return
        self._reset_detectors()
        await self._apply(self._machine.call())

    async def emergency_stop(self) -> None:
        """
        긴급 정지(HST-STAT-03, NF-11): 내던 소리와 듣던 말을 그 자리에서 멈춥니다.

        백엔드가 응답하지 않아도 멈춰야 하므로, 소리부터 끊고 그 뒤에 알립니다.
        """
        # 1) 소리부터 끊습니다. 통신을 기다리지 않습니다.
        self._playing_id = None
        self._follow_ups.clear()
        stopped = await self._player.stop_all()
        self._reset_detectors()

        # 2) 듣던 말을 버리고, 멈춘 말하기를 알립니다. 연결이 끊겼으면 알리지 못해도 됩니다.
        await self._apply(self._machine.stop())
        for speech_id in stopped:
            finished = SpeechFinished(speech_id=speech_id, reason=SpeechEndReason.STOPPED)
            if not await self._send(KIND_SPEECH_FINISHED, finished):
                return

    # ── 마이크 ──────────────────────────────────────────────────

    async def _capture_loop(self) -> None:
        # 마이크를 쓸 수 없는 동안에는 처음 한 번만 남깁니다. 마이크가 없는 PC의 로그가 넘치지 않게 합니다.
        is_microphone_down = False
        while True:
            try:
                frame = await self._microphone.read()
            except AudioDeviceError as error:
                if not is_microphone_down:
                    logger.warning(
                        "마이크를 쓸 수 없습니다(%s). %.1f초마다 다시 해 봅니다.",
                        error,
                        self._device_retry_seconds,
                    )
                is_microphone_down = True
                self._reset_detectors()
                await asyncio.sleep(self._device_retry_seconds)
                continue
            if is_microphone_down:
                logger.info("마이크를 다시 쓸 수 있습니다.")
                is_microphone_down = False
            await self._hear(frame)

    async def _hear(self, frame: bytes) -> None:
        """마이크의 토막 하나를 처리합니다."""
        # 1) 백엔드와 연결돼 있지 않거나 음소거면 소리를 버립니다.
        if not await self._sync_connection():
            return
        if self._machine.state is ListeningState.MUTED:
            return
        await self._report_wake_readiness()

        # 2) 감지기에 넘기고, 듣기 상태가 정한 일을 합니다.
        seconds = len(frame) / (PCM_SAMPLE_BYTES * self._microphone.sample_rate)
        effects = self._machine.hear(
            frame,
            seconds,
            wake=self._wake_word.detect(frame),
            is_speech=self._speech_detector.is_speech(frame),
        )
        await self._apply(effects)

        # 3) 듣는 중에만 마이크의 소리 크기를 재서 보냅니다(NF-07).
        if not self._machine.is_capturing:
            self._microphone_levels.clear()
            return
        levels = self._microphone_levels.add(frame)
        if levels is not None:
            await self._send_levels(LevelSource.MICROPHONE, levels)

    async def _sync_connection(self) -> bool:
        """
        연결이 새로 맺어졌거나 끊겼으면 그에 맞춥니다.

        @returns: 지금 연결돼 있으면 True
        """
        is_connected = self._link.is_connected
        if is_connected == self._was_connected:
            return is_connected
        self._was_connected = is_connected

        # 새로 연결됐으면 지금 상태를 알립니다.
        if is_connected:
            await self._apply([self._machine.report()])
            return True

        # 끊겼으면 넘기던 말과 재생을 모두 그만둡니다.
        logger.info("백엔드 연결이 끊겨 음성 대화를 처음 상태로 돌립니다.")
        self._machine.reset()
        self._reset_detectors()
        self._playing_id = None
        self._follow_ups.clear()
        await self._player.stop_all()
        return False

    async def _report_wake_readiness(self) -> None:
        """호출어 준비 여부가 마지막으로 알린 것과 달라졌으면 지금 듣기 상태와 함께 다시 알립니다."""
        if self._wake_word.is_ready == self._reported_wake_ready:
            return
        await self._apply([self._machine.report()])

    def _reset_detectors(self) -> None:
        self._wake_word.reset()
        self._speech_detector.reset()

    # ── 듣기 상태가 정한 일 ─────────────────────────────────────

    async def _apply(self, effects: list[Effect]) -> None:
        """듣기 상태가 정한 일을 차례대로 합니다. 연결이 끊겼으면 남은 일은 버립니다."""
        for effect in effects:
            if not await self._apply_one(effect):
                return

    async def _apply_one(self, effect: Effect) -> bool:
        match effect:
            case ReportState(state=state, follow_up_seconds=follow_up_seconds):
                wake_ready = self._wake_word.is_ready
                self._reported_wake_ready = wake_ready
                message = VoiceListening(
                    state=state, follow_up_seconds=follow_up_seconds, wake_ready=wake_ready
                )
                return await self._send(KIND_VOICE_LISTENING, message)
            case BeginUtterance(utterance_id=utterance_id):
                start = UtteranceStart(
                    utterance_id=utterance_id, sample_rate=self._microphone.sample_rate
                )
                return await self._send(KIND_UTTERANCE_START, start)
            case SendAudio(utterance_id=utterance_id, audio=audio):
                return await self._send_utterance_audio(utterance_id, audio)
            case EndUtterance(utterance_id=utterance_id):
                return await self._send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id=utterance_id))
            case CancelUtterance(utterance_id=utterance_id):
                return await self._send(
                    KIND_UTTERANCE_CANCEL, UtteranceCancel(utterance_id=utterance_id)
                )
            case StopPlayback():
                return await self._stop_for_barge_in()
            case AcknowledgeWake():
                self._start_wake_tone()
                return True

    async def _send_utterance_audio(self, utterance_id: str, audio: bytes) -> bool:
        """말의 소리를 보냅니다. 메시지 하나에 담을 수 있는 크기를 넘으면 나눠 보냅니다."""
        for start in range(0, len(audio), AUDIO_CHUNK_MAX_BYTES):
            chunk = audio[start : start + AUDIO_CHUNK_MAX_BYTES]
            message = UtteranceAudio(utterance_id=utterance_id, audio=pack_audio(chunk))
            if not await self._send(KIND_UTTERANCE_AUDIO, message):
                return False
        return True

    def _start_wake_tone(self) -> None:
        """호출 응답음을 냅니다. 듣기가 늦어지지 않게 따로 돌립니다."""
        if self._wake_tone is None:
            return
        task = asyncio.create_task(self._play_tone(self._wake_tone))
        self._tone_tasks.add(task)
        task.add_done_callback(self._tone_tasks.discard)

    async def _play_tone(self, tone: Tone) -> None:
        try:
            await self._speaker.play(tone.audio, tone.sample_rate)
        except AudioDeviceError:
            logger.warning("스피커를 쓸 수 없어 호출 응답음을 내지 못했습니다.")

    async def _stop_for_barge_in(self) -> bool:
        """끼어들었으니 재생을 멈추고, 멈춘 말하기마다 그 까닭을 알립니다(VO-05)."""
        self._playing_id = None
        self._follow_ups.clear()
        for speech_id in await self._player.stop_all():
            finished = SpeechFinished(speech_id=speech_id, reason=SpeechEndReason.BARGE_IN)
            if not await self._send(KIND_SPEECH_FINISHED, finished):
                return False
        return True

    # ── 백엔드가 보낸 메시지 ────────────────────────────────────

    async def _on_speech_audio(
        self, payload: SpeechAudio, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        self._player.add_audio(
            payload.speech_id, payload.segment, payload.sample_rate, payload.audio
        )

    async def _on_speech_end(
        self, payload: SpeechEnd, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        if payload.follow_up_seconds is not None:
            self._follow_ups[payload.speech_id] = payload.follow_up_seconds
        self._player.add_end(payload.speech_id, has_failed=payload.has_failed)

    async def _on_speech_stop(
        self, payload: SpeechStop, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        was_playing = payload.speech_id == self._playing_id
        self._follow_ups.pop(payload.speech_id, None)
        if not await self._player.stop(payload.speech_id):
            return
        if was_playing:
            self._playing_id = None
            await self._apply(self._machine.playback_ended(is_completed=False))
        finished = SpeechFinished(speech_id=payload.speech_id, reason=SpeechEndReason.STOPPED)
        await self._send(KIND_SPEECH_FINISHED, finished)

    async def _on_utterance_result(
        self, payload: UtteranceResult, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        # 말을 넘긴 뒤에는 이미 대기로 돌아와 있습니다. 결과는 기록만 남깁니다.
        logger.debug("넘긴 말의 결과: %s", payload.outcome)
        if payload.outcome is not UtteranceOutcome.CALLED:
            return
        # 부르는 이름만 들렸으면 호출로 봅니다. 응답음을 내고 그 뒤의 말을 듣습니다.
        await self.call()

    # ── 재생의 진행(PlaybackListener) ───────────────────────────

    async def playback_began(self, speech_id: str) -> None:
        """말하기 하나의 첫 소리를 내기 시작했습니다. 후속 대기 중이었으면 대기로 돌아갑니다."""
        self._playing_id = speech_id
        await self._apply(self._machine.playback_began())

    async def segment_started(self, speech_id: str, segment: int) -> None:
        """문장 하나를 내기 시작했음을 백엔드에 알립니다(VR-19)."""
        started = SpeechSegmentStarted(speech_id=speech_id, segment=segment)
        await self._send(KIND_SPEECH_SEGMENT_STARTED, started)

    async def speaker_levels(self, levels: Levels) -> None:
        """방금 낸 소리의 크기를 보냅니다."""
        await self._send_levels(LevelSource.SPEAKER, levels)

    async def playback_finished(self, speech_id: str, *, is_completed: bool) -> None:
        """
        받은 음성을 모두 냈음을 알립니다.

        끝까지 들려줬으면 후속 대기를 먼저 알리고 재생이 끝났음을 알립니다. 순서가 바뀌면
        화면이 잠깐 대기 표시로 돌아갑니다.
        """
        follow_up_seconds = self._follow_ups.pop(speech_id, None)
        if speech_id == self._playing_id:
            self._playing_id = None
            effects = self._machine.playback_ended(
                is_completed=is_completed, follow_up_seconds=follow_up_seconds
            )
            await self._apply(effects)
        finished = SpeechFinished(speech_id=speech_id, reason=SpeechEndReason.COMPLETED)
        await self._send(KIND_SPEECH_FINISHED, finished)

    # ── 보내기 ──────────────────────────────────────────────────

    async def _send_levels(self, source: LevelSource, levels: Levels) -> None:
        message = AudioLevels(source=source, overall=levels.overall, bands=levels.bands)
        await self._send(KIND_AUDIO_LEVELS, message)

    async def _send(self, kind: str, payload: BaseModel) -> bool:
        """
        백엔드로 메시지 하나를 보냅니다.

        @returns: 보냈으면 True, 연결이 끊겨 보내지 못했으면 False
        """
        try:
            await self._link.send(kind, payload)
        except LinkClosedError:
            return False
        return True
