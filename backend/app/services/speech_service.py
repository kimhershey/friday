"""
@file speech_service.py
@description service 계층(SVC-VOICE-02) — 답을 문장 단위로 음성으로 만들어 호스트 에이전트에 재생시킵니다.
@module backend.app.services.speech_service

문장이 오는 대로 차례로 음성을 만들어 보내므로, 답 전체가 완성되기 전에 첫 문장이 재생됩니다(VO-04).
호스트 에이전트가 알려 주는 재생 진행으로 실제로 소리 낸 데까지를 기억합니다(VR-19).
음성을 끝내 만들지 못하면 호스트 에이전트가 안내음을 내게 하고, 화면에도 그 사실을 알립니다(VR-18).
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Protocol

from backend.app.ports.speech_engines import (
    SpeechEngineError,
    SpeechSynthesizer,
    SynthesizedSpeech,
)
from backend.app.schemas.voice_status import EVENT_SPEECH_OUTPUT, SpeechOutputStatus
from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from backend.app.services.pcm_gain import scale_pcm16
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_output_service import SpeechStyle
from backend.app.services.voice_phrases import NOTICE_SENSITIVE_HIDDEN
from backend.app.services.voice_session_service import VoiceSessionService
from harness.parsing.sensitive_text import has_sensitive_value
from harness.parsing.speech_text import speakable_text
from shared.domain.voice import (
    AUDIO_CHUNK_MAX_BYTES,
    PCM_SAMPLE_BYTES,
    SpeechEndReason,
    VoiceActivity,
)
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_SPEECH_STOP,
    SpeechAudio,
    SpeechEnd,
    SpeechFinished,
    SpeechSegmentStarted,
    SpeechStop,
    pack_audio,
)

logger = logging.getLogger(__name__)

# 문장 하나의 음성을 만드는 횟수. 실패하면 한 번 다시 해 봅니다(VR-18).
_SYNTHESIS_ATTEMPTS = 2
# 끝까지 전한 것으로 보는 결과. 음성을 만들지 못한 답은 화면에 남으므로 전한 것으로 봅니다.
_DELIVERED_REASONS = frozenset({SpeechEndReason.COMPLETED, SpeechEndReason.FAILED})
# 호스트 에이전트가 알릴 수 있는 끝난 까닭. 나머지는 백엔드만 씁니다.
_AGENT_REASONS = frozenset(
    {SpeechEndReason.COMPLETED, SpeechEndReason.BARGE_IN, SpeechEndReason.STOPPED}
)

type SpeechCallback = Callable[[], None]


@dataclass(frozen=True)
class ResumeSentence:
    """
    끊긴 말하기에서, 이어 말할 때 다시 소리 낼 문장 하나(VR-13).

    @param text: 문장의 글
    @param is_heard_before: 앞서 소리 내기 시작한 문장인지. 끊긴 문장은 처음부터 다시 말하되
        기록에는 이미 들어 있으므로 다시 남기지 않습니다.
    """

    text: str
    is_heard_before: bool


@dataclass(frozen=True)
class SpeechOutcome:
    """
    말하기 하나의 결과.

    @param reason: 끝난 까닭
    @param spoken_text: 실제로 소리 낸 데까지의 글(기록에 남길 것만)
    @param resume: 끝까지 전하지 못했을 때, 끊긴 문장부터 남은 문장. 다 전했으면 비어 있습니다.
    """

    reason: SpeechEndReason
    spoken_text: str
    resume: tuple[ResumeSentence, ...] = ()

    @property
    def is_delivered(self) -> bool:
        """답이 끝까지 전해졌는지."""
        return self.reason in _DELIVERED_REASONS


@dataclass
class _Segment:
    """
    말할 문장 하나.

    @param index: 말하기 안에서의 번호
    @param text: 원래 글(기록에 남기는 글)
    @param speakable: 소리 내어 읽을 글. 읽을 것이 없으면 빈 글
    @param is_recorded: 대화 기록에 남길 글인지. 안내 문구는 남기지 않습니다.
    @param is_resumable: 끊기면 이어 말할 문장인지. 답의 문장은 이어 말하고 안내 문구는 버립니다.
    @param is_discarded: 보내기 전에 버렸는지
    """

    index: int
    text: str
    speakable: str
    is_recorded: bool
    is_resumable: bool
    is_discarded: bool = False


class Speech:
    """
    말하기 하나. 문장을 받는 대로 음성으로 만들어 보내고, 재생이 끝나기를 기다립니다.

    `SpeechService.begin`으로만 만듭니다.
    """

    def __init__(
        self,
        *,
        service: "SpeechService",
        on_started: SpeechCallback | None,
        on_interrupted: SpeechCallback | None,
        follow_up_seconds: float | None = None,
    ) -> None:
        self.id = uuid.uuid4().hex
        self._follow_up_seconds = follow_up_seconds
        self._service = service
        self._on_started = on_started
        self._on_interrupted = on_interrupted
        self._segments: list[_Segment] = []
        self._queue: asyncio.Queue[_Segment | None] = asyncio.Queue()
        self._is_closed = False
        # 민감한 값을 읽지 않는다는 안내를 이 말하기에서 이미 했는지(VR-15).
        self._has_told_sensitive = False
        self._has_failed = False
        # 호스트 에이전트가 소리 내기 시작했다고 알린 마지막 문장의 번호.
        self._last_started = -1
        # 보낸 음성의 길이(초). 재생이 끝났다는 알림을 얼마나 기다릴지 정합니다.
        self._sent_seconds = 0.0
        self._speaking = ExitStack()
        self._outcome: SpeechOutcome | None = None
        self._ended = asyncio.Event()
        self._worker = asyncio.create_task(self._run())

    @property
    def has_audible_text(self) -> bool:
        """소리 낼 문장을 하나라도 받았는지."""
        return any(segment.speakable and not segment.is_discarded for segment in self._segments)

    @property
    def has_hidden_text(self) -> bool:
        """민감한 값이 들어 있어 읽지 않고 안내로 바꾼 문장이 있는지(VR-15)."""
        return self._has_told_sensitive

    @property
    def is_ended(self) -> bool:
        """말하기가 끝났는지(다 들려줬거나 도중에 그쳤는지)."""
        return self._outcome is not None

    @property
    def resume(self) -> tuple[ResumeSentence, ...]:
        """끝까지 전하지 못하고 끝난 말하기의, 끊긴 문장부터 남은 문장. 그 밖에는 비어 있습니다."""
        if self._outcome is None:
            return ()
        return self._outcome.resume

    @property
    def spoken_text(self) -> str:
        """지금까지 실제로 소리 낸 데까지의 글."""
        if self._outcome is not None:
            return self._outcome.spoken_text
        return self._text_until(self._last_started)

    def say(self, text: str, *, is_recorded: bool = True, is_repeat: bool = False) -> None:
        """
        문장 하나를 말할 차례에 넣습니다. 닫았거나 끝난 뒤에는 아무 일도 하지 않습니다.

        @param text: 말할 문장. 읽을 수 없는 부분(코드, 주소, 꾸밈 기호)은 빼고 소리 냅니다.
            비밀번호 같은 민감한 값이 든 문장은 읽지 않고, 읽지 않는 까닭을 한 번 말합니다(VR-15).
        @param is_recorded: 대화 기록에 남길 글인지. 안내 문구는 False로 넣습니다.
        @param is_repeat: 앞서 한 답의 문장을 다시 말하는 것인지(VR-13). 기록에 이미 있으므로
            `is_recorded`는 False로 넣되, 끊기면 이어 말할 문장으로 칩니다.
        """
        if self._is_closed:
            return
        segment = _Segment(
            index=len(self._segments),
            text=text,
            speakable=self._speakable(text),
            is_recorded=is_recorded,
            is_resumable=is_recorded or is_repeat,
        )
        self._segments.append(segment)
        self._queue.put_nowait(segment)

    def _speakable(self, text: str) -> str:
        """문장에서 소리 내어 읽을 글을 정합니다. 민감한 값이 든 문장은 안내로 바꿉니다(VR-15)."""
        if not has_sensitive_value(text):
            return speakable_text(text)
        # 안내는 말하기 하나에 한 번만 합니다. 그 뒤의 민감한 문장은 말없이 넘깁니다.
        if self._has_told_sensitive:
            return ""
        self._has_told_sensitive = True
        return NOTICE_SENSITIVE_HIDDEN

    def discard_unsent(self) -> None:
        """아직 음성으로 만들지 않은 문장을 버립니다. 모델이 답을 처음부터 다시 만들 때 부릅니다."""
        while not self._queue.empty():
            segment = self._queue.get_nowait()
            if segment is not None:
                segment.is_discarded = True

    def close(self) -> None:
        """더 말할 문장이 없음을 알립니다. 넣어 둔 문장은 끝까지 말합니다."""
        if self._is_closed:
            return
        self._is_closed = True
        self._queue.put_nowait(None)

    async def wait(self) -> SpeechOutcome:
        """
        말하기가 끝날 때까지 기다립니다.

        @returns: 끝난 까닭과 실제로 소리 낸 글
        """
        await self._ended.wait()
        if self._outcome is None:
            raise RuntimeError("말하기가 끝났는데 결과가 없습니다")
        return self._outcome

    def segment_started(self, segment: int) -> None:
        """호스트 에이전트가 그 문장의 소리를 내기 시작했음을 적습니다."""
        if self._outcome is not None:
            return
        is_first_sound = self._last_started < 0
        self._last_started = max(self._last_started, segment)
        if not is_first_sound:
            return
        # 첫 소리가 나는 때부터 화면에 말하는 중으로 보입니다.
        self._speaking.enter_context(self._service.voice.activity(VoiceActivity.SPEAKING))
        if self._on_started is not None:
            self._on_started()

    def end(self, reason: SpeechEndReason) -> None:
        """
        말하기를 끝냅니다. 이미 끝났으면 아무 일도 하지 않습니다.

        @param reason: 끝난 까닭
        """
        if self._outcome is not None:
            return
        # 음성을 만들지 못해 그친 말하기는, 받은 데까지 재생을 마쳤어도 실패로 적습니다.
        if reason is SpeechEndReason.COMPLETED and self._has_failed:
            reason = SpeechEndReason.FAILED

        is_delivered = reason in _DELIVERED_REASONS
        last_spoken = len(self._segments) if is_delivered else self._last_started
        self._outcome = SpeechOutcome(
            reason=reason,
            spoken_text=self._text_until(last_spoken),
            resume=() if is_delivered else self._resume_from(self._last_started),
        )
        self._is_closed = True
        self._speaking.close()
        self._service.forget(self)
        self._ended.set()

        # 음성을 만들어 보내던 일을 그만둡니다. 그 일이 스스로 끝내는 중이면 그대로 둡니다.
        if self._worker is not asyncio.current_task():
            self._worker.cancel()
        if not self._outcome.is_delivered and self._on_interrupted is not None:
            self._on_interrupted()

    def _text_until(self, last_index: int) -> str:
        """그 번호의 문장까지, 기록에 남길 글을 이어 붙입니다."""
        return "".join(
            segment.text
            for segment in self._segments
            if segment.is_recorded and not segment.is_discarded and segment.index <= last_index
        )

    def _resume_from(self, last_started: int) -> tuple[ResumeSentence, ...]:
        """
        끊긴 문장부터 남은 문장을 모읍니다. 소리가 나기 전에 그쳤으면 처음부터입니다.

        @param last_started: 소리 내기 시작한 마지막 문장의 번호. 없으면 -1
        """
        return tuple(
            ResumeSentence(
                text=segment.text,
                is_heard_before=not segment.is_recorded or segment.index <= last_started,
            )
            for segment in self._segments
            if segment.is_resumable and not segment.is_discarded and segment.index >= last_started
        )

    async def _run(self) -> None:
        """문장을 차례로 음성으로 만들어 보내고, 재생이 끝났다는 알림을 기다립니다."""
        try:
            is_connected = await self._send_segments()
            if is_connected:
                end = SpeechEnd(
                    speech_id=self.id,
                    has_failed=self._has_failed,
                    follow_up_seconds=self._follow_up_seconds,
                )
                is_connected = await self._service.host.send(KIND_SPEECH_END, end)
            if not is_connected:
                self.end(SpeechEndReason.DISCONNECTED)
                return
            await self._wait_for_playback()
        except Exception:
            logger.exception("말하기를 이어 가지 못했습니다")
            self.end(SpeechEndReason.FAILED)

    async def _send_segments(self) -> bool:
        """
        넣어 둔 문장을 닫힐 때까지 차례로 음성으로 만들어 보냅니다.

        @returns: 호스트 에이전트에 닿았으면 True. 연결이 끊겨 보내지 못했으면 False
        """
        while True:
            segment = await self._queue.get()
            if segment is None:
                return True
            if segment.is_discarded or not segment.speakable:
                continue

            # 두 번 해도 음성을 만들지 못하면 여기서 그칩니다. 답은 화면에 남습니다(VR-18).
            synthesized = await self._service.synthesize(segment.speakable)
            if synthesized is None:
                self._has_failed = True
                self._is_closed = True
                return True
            if not await self._send_audio(segment.index, synthesized):
                return False

    async def _send_audio(self, segment: int, synthesized: SynthesizedSpeech) -> bool:
        """문장 하나의 음성을 메시지 크기에 맞게 나눠 보냅니다."""
        audio = synthesized.audio
        for start in range(0, len(audio), AUDIO_CHUNK_MAX_BYTES):
            chunk = audio[start : start + AUDIO_CHUNK_MAX_BYTES]
            message = SpeechAudio(
                speech_id=self.id,
                segment=segment,
                sample_rate=synthesized.sample_rate,
                audio=pack_audio(chunk),
                is_segment_end=start + AUDIO_CHUNK_MAX_BYTES >= len(audio),
            )
            if not await self._service.host.send(KIND_SPEECH_AUDIO, message):
                return False
        self._sent_seconds += len(audio) / (synthesized.sample_rate * PCM_SAMPLE_BYTES)
        return True

    async def _wait_for_playback(self) -> None:
        """재생이 끝났다는 알림을 기다립니다. 보낸 길이보다 한참 지나도 없으면 끊긴 것으로 봅니다."""
        limit_seconds = self._sent_seconds + self._service.playback_margin_seconds
        try:
            await asyncio.wait_for(self._ended.wait(), limit_seconds)
        except TimeoutError:
            logger.warning("재생이 끝났다는 알림이 오지 않아 말하기를 끝냅니다")
            self.end(SpeechEndReason.DISCONNECTED)


class NoticeVoices(Protocol):
    """미리 만들어 둔 안내 음성을 찾는 약속(VR-02)."""

    async def find(self, text: str) -> SynthesizedSpeech | None:
        """
        @param text: 소리 내어 읽을 글
        @returns: 미리 만든 소리. 없으면 None
        """
        ...


def _scaled(speech: SynthesizedSpeech, gain: float) -> SynthesizedSpeech:
    """소리의 크기를 지금의 음량으로 맞춥니다."""
    return SynthesizedSpeech(audio=scale_pcm16(speech.audio, gain), sample_rate=speech.sample_rate)


class SpeechService:
    """말하기 서비스. 호스트 에이전트가 하나뿐이므로 소리는 한 곳으로만 나갑니다."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        voice: VoiceSessionService,
        stream: StatusStreamService,
        synthesizer: SpeechSynthesizer,
        playback_margin_seconds: float,
        style: Callable[[], SpeechStyle] = SpeechStyle,
        notice_voices: NoticeVoices | None = None,
        logs_text: bool = False,
    ) -> None:
        """
        @param logs_text: 소리 내어 읽은 문장을 로그에 그대로 남길지. 끄면 글자 수와 걸린 시간만 남깁니다.
        @param host: 호스트 에이전트 연결. 재생 진행 메시지의 처리기를 여기에 등록합니다.
        @param voice: 말하는 중임을 화면에 알리는 음성 세션 서비스
        @param stream: 음성을 만들지 못하고 있음을 화면으로 넘기는 상태 전달 서비스
        @param synthesizer: 음성 합성 어댑터
        @param playback_margin_seconds: 재생이 끝났다는 알림을, 보낸 음성의 길이보다 더 기다리는 시간
        @param style: 지금 문장을 말할 속도와 크기를 주는 함수(VR-14). 넘기지 않으면 보통으로 말합니다.
        @param notice_voices: 미리 만들어 둔 안내 음성(VR-02). 음성을 만들지 못할 때 여기서 찾습니다.
        """
        self.host = host
        self.voice = voice
        self.playback_margin_seconds = playback_margin_seconds
        self._stream = stream
        self._synthesizer = synthesizer
        self._style = style
        self._notice_voices = notice_voices
        self._logs_text = logs_text
        self._active: dict[str, Speech] = {}
        # 가장 최근에 음성을 만들려다 끝내 만들지 못했는지. 화면이 이 값으로 알림을 보입니다.
        self._output = SpeechOutputStatus()
        self._stream.publish(EVENT_SPEECH_OUTPUT, self._output, keep=True)

        host.router.register(
            KIND_SPEECH_SEGMENT_STARTED, SpeechSegmentStarted, self._on_segment_started
        )
        host.router.register(KIND_SPEECH_FINISHED, SpeechFinished, self._on_finished)
        host.add_connection_listener(self._on_connection_changed)

    @property
    def output(self) -> SpeechOutputStatus:
        """음성으로 답하는 일의 지금 상태."""
        return self._output

    def begin(
        self,
        *,
        on_started: SpeechCallback | None = None,
        on_interrupted: SpeechCallback | None = None,
        follow_up_seconds: float | None = None,
    ) -> Speech:
        """
        말하기 하나를 시작합니다.

        @param on_started: 첫 소리가 날 때 불릴 함수
        @param on_interrupted: 끝까지 전하지 못하고 끝났을 때(끼어들기, 정지, 연결 끊김) 불릴 함수
        @param follow_up_seconds: 끝까지 들려준 뒤 호출어 없이 대답을 기다릴 시간(초). 대답을
            기다리는 말(승인을 묻는 말)에만 넣습니다.
        @returns: 문장을 넣을 말하기
        """
        speech = Speech(
            service=self,
            on_started=on_started,
            on_interrupted=on_interrupted,
            follow_up_seconds=follow_up_seconds,
        )
        self._active[speech.id] = speech
        return speech

    async def stop(self, speech: Speech) -> None:
        """
        말하기 하나만 멈춥니다. 이미 끝난 말하기면 아무 일도 하지 않습니다.

        @param speech: 멈출 말하기
        """
        if speech.id not in self._active:
            return
        await self.host.send(KIND_SPEECH_STOP, SpeechStop(speech_id=speech.id))
        speech.end(SpeechEndReason.STOPPED)

    async def stop_all(self) -> None:
        """하고 있는 말하기를 모두 멈춥니다. 호스트 에이전트에도 재생을 멈추라고 알립니다."""
        for speech in list(self._active.values()):
            await self.host.send(KIND_SPEECH_STOP, SpeechStop(speech_id=speech.id))
            speech.end(SpeechEndReason.STOPPED)

    def close(self) -> None:
        """하고 있는 말하기를 모두 끝냅니다. 백엔드가 내려갈 때 부릅니다."""
        for speech in list(self._active.values()):
            speech.end(SpeechEndReason.DISCONNECTED)

    def forget(self, speech: Speech) -> None:
        """끝난 말하기를 목록에서 뺍니다."""
        self._active.pop(speech.id, None)

    async def synthesize(self, text: str) -> SynthesizedSpeech | None:
        """
        문장 하나를 음성으로 만듭니다. 실패하면 한 번 다시 해 봅니다(VR-18).

        @param text: 소리 내어 읽을 글
        @returns: 만든 음성. 끝내 만들지 못했으면 None
        """
        # 속도와 음량은 문장마다 다시 읽습니다. 바꾸면 다음 문장부터 따릅니다(VR-14).
        style = self._style()
        for attempt in range(1, _SYNTHESIS_ATTEMPTS + 1):
            started = time.monotonic()
            try:
                synthesized = await self._synthesizer.synthesize(text, speed=style.speed)
            except SpeechEngineError as error:
                logger.warning(
                    "음성을 만들지 못했습니다(%d번째 시도): %s",
                    attempt,
                    error,
                )
                continue
            self._report_output(is_failing=False)
            self._log_spoken(text, synthesized, time.monotonic() - started)
            return _scaled(synthesized, style.gain)

        # 정해 둔 안내라면 미리 만들어 둔 소리로 말합니다(VR-02). 음량만 지금 값으로 맞춥니다.
        if self._notice_voices is not None:
            prepared = await self._notice_voices.find(text)
            if prepared is not None:
                return _scaled(prepared, style.gain)
        self._report_output(is_failing=True)
        return None

    def _log_spoken(self, text: str, speech: SynthesizedSpeech, took_seconds: float) -> None:
        """
        소리 내어 읽을 문장 하나를 로그에 남깁니다. 무엇을 얼마나 길게 말했는지 뒤에 살필 수 있게 합니다.

        문장에는 사용자의 정보가 들어 있을 수 있어, 글은 살피는 설정을 켰을 때만 남깁니다.

        @param text: 읽을 글
        @param speech: 만든 음성
        @param took_seconds: 만드는 데 걸린 시간(초)
        """
        audio_seconds = len(speech.audio) / (PCM_SAMPLE_BYTES * speech.sample_rate)
        # 살피는 설정을 켰어도 비밀 값으로 보이는 글은 남기지 않습니다.
        if self._logs_text and not has_sensitive_value(text):
            logger.info(
                "말할 문장을 만들었습니다 (%d자, 만드는 데 %.1f초, 소리 %.1f초): %s",
                len(text),
                took_seconds,
                audio_seconds,
                text,
            )
            return
        logger.info(
            "말할 문장을 만들었습니다 (%d자, 만드는 데 %.1f초, 소리 %.1f초)",
            len(text),
            took_seconds,
            audio_seconds,
        )

    def _report_output(self, *, is_failing: bool) -> None:
        """음성을 만들 수 있는지가 바뀌었으면 화면에 알립니다(VR-18)."""
        if is_failing == self._output.is_failing:
            return
        self._output = SpeechOutputStatus(is_failing=is_failing)
        self._stream.publish(EVENT_SPEECH_OUTPUT, self._output, keep=True)

    def _on_connection_changed(self, _is_connected: bool) -> None:
        # 재생하던 호스트 에이전트가 사라졌으므로, 하던 말하기는 여기까지입니다.
        self.close()

    async def _on_segment_started(
        self, payload: SpeechSegmentStarted, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        speech = self._active.get(payload.speech_id)
        if speech is not None:
            speech.segment_started(payload.segment)

    async def _on_finished(
        self, payload: SpeechFinished, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 이미 끝낸 말하기(정지 뒤에 온 알림)는 목록에 없습니다.
        speech = self._active.get(payload.speech_id)
        if speech is None:
            return
        reason = payload.reason if payload.reason in _AGENT_REASONS else SpeechEndReason.STOPPED
        speech.end(reason)
