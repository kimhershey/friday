"""
@file voice_turn_service.py
@description service 계층(SVC-VOICE-01, 03) — 사용자의 말 하나를 글로 바꾸고, 답을 만들어 음성으로 전합니다. 끼어들기와 정지도 여기서 처리합니다.
@module backend.app.services.voice_turn_service

호스트 에이전트가 넘기는 말(`voice.utterance.*`)을 받아 음성 인식에 이어서 보내고,
알아들은 글로 대화 서비스의 턴을 돌려 문장이 나오는 대로 말하기 서비스에 넘깁니다.
말하는 중이나 생각하는 중에 새 말이 시작되면 하던 답을 그만둡니다(VO-05).
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import ExitStack, aclosing
from dataclasses import dataclass, field

from backend.app.core.errors import ApiError
from backend.app.ports.speech_engines import SpeechEngineError, SpeechRecognizer
from backend.app.schemas.conversations import (
    MAX_INPUT_CHARACTERS,
    AnswerDeltaEvent,
    AnswerRestartedEvent,
    TurnRequestBody,
)
from backend.app.schemas.voice_status import EVENT_TURN, VoiceTurnPhase, VoiceTurnView
from backend.app.services.conversation_service import ConversationService, SpokenInput
from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from backend.app.services.speech_service import Speech, SpeechService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_phrases import (
    NOTICE_NO_ANSWER,
    NOTICE_NOT_HEARD,
    NOTICE_ON_SCREEN,
    NOTICE_STOPPED,
    is_stop_command,
    notice_for_error,
)
from backend.app.services.voice_session_service import VoiceSessionService
from shared.config.settings import VoiceSettings
from shared.domain.voice import PCM_SAMPLE_BYTES, UtteranceOutcome, VoiceActivity
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_CANCEL,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
    UtteranceAudio,
    UtteranceCancel,
    UtteranceEnd,
    UtteranceResult,
    UtteranceStart,
)

logger = logging.getLogger(__name__)


class _SpokenAnswer:
    """답을 음성으로 전하는 쪽. 대화 서비스가 이것으로 실제로 소리 낸 데까지를 압니다(VR-19)."""

    def __init__(self, speech: Speech) -> None:
        self._speech = speech
        # 모델이 답을 다 만들었는지. 그 뒤로는 재생이 끝나기만 기다립니다.
        self.is_generation_done = False

    async def finish(self, *, has_answer: bool) -> bool:
        """답을 다 만들었을 때 불립니다. 재생이 끝날 때까지 기다립니다."""
        self.is_generation_done = True
        # 소리 낼 것이 없으면 침묵하지 않고 안내를 말합니다(VR-01, VR-05).
        if not self._speech.has_audible_text:
            notice = NOTICE_ON_SCREEN if has_answer else NOTICE_NO_ANSWER
            self._speech.say(notice, is_recorded=False)
        self._speech.close()
        outcome = await self._speech.wait()
        return outcome.is_delivered

    def delivered_text(self) -> str:
        """지금까지 실제로 소리 낸 답의 글."""
        return self._speech.spoken_text


@dataclass
class _Utterance:
    """
    받고 있거나 답하고 있는 말 하나.

    @param id: 호스트 에이전트가 붙인 식별 값
    @param sample_rate: 소리의 표본 주파수(Hz)
    @param max_bytes: 받아들이는 소리의 최대 크기
    """

    id: str
    sample_rate: int
    max_bytes: int
    chunks: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    received_bytes: int = 0
    is_ended: bool = False
    # 말이 끝난 뒤부터 첫 소리가 날 때까지 화면에 생각하는 중으로 보입니다.
    thinking: ExitStack = field(default_factory=ExitStack)
    delivery: _SpokenAnswer | None = None
    task: asyncio.Task[None] | None = None
    is_cancel_requested: bool = False

    async def audio(self) -> AsyncIterator[bytes]:
        """받은 소리 조각을 말이 끝날 때까지 차례로 내줍니다."""
        while True:
            chunk = await self.chunks.get()
            if chunk is None:
                return
            yield chunk


class VoiceTurnService:
    """음성 턴 서비스. 호스트 에이전트가 하나뿐이므로 한 번에 말 하나만 다룹니다."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        voice: VoiceSessionService,
        speech: SpeechService,
        conversations: ConversationService,
        recognizer: SpeechRecognizer,
        stream: StatusStreamService,
        settings: VoiceSettings,
    ) -> None:
        """
        @param host: 호스트 에이전트 연결. 말을 넘기는 메시지의 처리기를 여기에 등록합니다.
        @param voice: 생각하는 중임을 화면에 알리는 음성 세션 서비스
        @param speech: 말하기 서비스
        @param conversations: 대화 서비스
        @param recognizer: 음성 인식 어댑터
        @param stream: 음성 턴의 모습을 화면으로 넘기는 상태 전달 서비스
        @param settings: 음성 대화의 한도(환경변수에서 읽은 값)
        """
        self._host = host
        self._voice = voice
        self._speech = speech
        self._conversations = conversations
        self._recognizer = recognizer
        self._stream = stream
        self._settings = settings
        self._current: _Utterance | None = None
        # 가장 늦게 시작한 말의 일. 다음 말은 이 일이 기록을 마친 뒤에 턴을 시작합니다.
        self._last_task: asyncio.Task[None] | None = None
        # 아직 끝나지 않은 말의 일. 뒤의 말이 먼저 끝날 수 있어(알아듣지 못한 말) 모두 들고 있습니다.
        self._running: set[asyncio.Task[None]] = set()

        host.router.register(KIND_UTTERANCE_START, UtteranceStart, self._on_start)
        host.router.register(KIND_UTTERANCE_AUDIO, UtteranceAudio, self._on_audio)
        host.router.register(KIND_UTTERANCE_END, UtteranceEnd, self._on_end)
        host.router.register(KIND_UTTERANCE_CANCEL, UtteranceCancel, self._on_cancel)
        host.add_connection_listener(self._on_connection_changed)

    async def stop(self) -> None:
        """하던 답과 말하기를 멈춥니다(정지 단추, AG-03). 거기까지 말한 것은 기록에 남습니다."""
        await self._interrupt()

    async def drain(self) -> None:
        """하던 말의 일이 기록까지 마치기를 기다립니다. 앱을 끝낼 때와 테스트에서 씁니다."""
        running = [task for task in self._running if not task.done()]
        if running:
            await asyncio.wait(running)

    async def aclose(self) -> None:
        """하던 일을 모두 그만두고 끝나기를 기다립니다. 백엔드가 내려갈 때 부릅니다."""
        self._speech.close()
        if self._current is not None:
            self._cancel_unless_delivering(self._current)
        await self.drain()

    # ── 호스트 에이전트의 메시지 ───────────────────────────────

    async def _on_start(
        self, payload: UtteranceStart, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 답하는 중에 새 말이 시작됐으면 끼어든 것입니다. 하던 답을 그만둡니다.
        await self._interrupt()

        seconds = self._settings.max_utterance_seconds
        utterance = _Utterance(
            id=payload.utterance_id,
            sample_rate=payload.sample_rate,
            max_bytes=int(seconds * payload.sample_rate) * PCM_SAMPLE_BYTES,
        )
        self._current = utterance
        utterance.task = asyncio.create_task(self._run(utterance, self._last_task))
        self._last_task = utterance.task
        self._running.add(utterance.task)
        utterance.task.add_done_callback(self._running.discard)

    async def _on_audio(
        self, payload: UtteranceAudio, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        utterance = self._receiving(payload.utterance_id)
        if utterance is None:
            return
        # 너무 긴 말은 한도에서 끊고, 거기까지를 말 하나로 봅니다.
        if utterance.received_bytes + len(payload.audio) > utterance.max_bytes:
            logger.warning("말이 한도보다 길어 여기까지만 듣습니다")
            self._mark_ended(utterance)
            return
        utterance.received_bytes += len(payload.audio)
        utterance.chunks.put_nowait(payload.audio)

    async def _on_end(
        self, payload: UtteranceEnd, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        utterance = self._receiving(payload.utterance_id)
        if utterance is not None:
            self._mark_ended(utterance)

    async def _on_cancel(
        self, payload: UtteranceCancel, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        utterance = self._receiving(payload.utterance_id)
        if utterance is not None:
            self._cancel_unless_delivering(utterance)

    def _on_connection_changed(self, _is_connected: bool) -> None:
        # 말을 넘기던 호스트 에이전트가 사라졌으므로 받던 말은 버립니다.
        # 답하던 중이었다면 말하기 서비스가 말하기를 끝내면서 이 일도 그만두게 합니다.
        if self._current is not None and not self._current.is_ended:
            self._cancel_unless_delivering(self._current)

    def _receiving(self, utterance_id: str) -> _Utterance | None:
        """그 식별 값의 말을 아직 받고 있으면 내줍니다. 지난 말의 메시지는 버립니다."""
        utterance = self._current
        if utterance is None or utterance.id != utterance_id or utterance.is_ended:
            return None
        return utterance

    def _mark_ended(self, utterance: _Utterance) -> None:
        """말이 끝났음을 적고, 이때부터 화면에 생각하는 중으로 보입니다."""
        utterance.is_ended = True
        utterance.thinking.enter_context(self._voice.activity(VoiceActivity.THINKING))
        utterance.chunks.put_nowait(None)

    # ── 끼어들기와 정지 ───────────────────────────────────────

    async def _interrupt(self) -> None:
        """하던 말하기를 멈추고, 답을 만들던 일을 그만둡니다."""
        # 말하기가 끝나면 그 말하기의 턴이 소리 낸 데까지를 기록하고 스스로 끝납니다.
        await self._speech.stop_all()
        if self._current is not None:
            self._cancel_unless_delivering(self._current)

    def _cancel_unless_delivering(self, utterance: _Utterance) -> None:
        """
        말 하나의 일을 그만두게 합니다. 한 번만 취소합니다.

        답을 다 만들고 재생이 끝나기만 기다리는 중이면 취소하지 않습니다. 말하기가 끝나면
        스스로 기록을 마치고 끝나기 때문입니다.
        """
        task = utterance.task
        if utterance.is_cancel_requested or task is None or task.done():
            return
        if utterance.delivery is not None and utterance.delivery.is_generation_done:
            return
        utterance.is_cancel_requested = True
        task.cancel()

    # ── 말 하나의 처리 ───────────────────────────────────────

    async def _run(self, utterance: _Utterance, previous: asyncio.Task[None] | None) -> None:
        """말 하나를 끝까지 다룹니다: 글로 바꾸고, 답을 만들어 말합니다."""
        try:
            await self._handle(utterance, previous)
        except Exception:
            # 어떤 오류에도 침묵하지 않습니다(VR-01). 내부 오류 문구는 말하지 않습니다(VR-11).
            logger.exception("음성 턴을 끝까지 다루지 못했습니다")
            await self._say_notice(utterance, NOTICE_NO_ANSWER)
        finally:
            utterance.thinking.close()
            if self._current is utterance:
                self._current = None

    async def _handle(self, utterance: _Utterance, previous: asyncio.Task[None] | None) -> None:
        # 1) 말을 글로 바꿉니다. 소리는 말하는 도중에 이어서 음성 인식 서버로 갑니다.
        try:
            transcript = await self._recognizer.transcribe(
                utterance.audio(), sample_rate=utterance.sample_rate
            )
        except SpeechEngineError as error:
            logger.warning("말을 글로 바꾸지 못했습니다: %s", error)
            await self._reply(utterance, UtteranceOutcome.ACCEPTED)
            await self._say_notice(utterance, NOTICE_NOT_HEARD)
            return

        # 2) 잡음이나 빈 인식은 입력으로 세지 않습니다(VR-01).
        text = transcript.text.strip()[:MAX_INPUT_CHARACTERS]
        if not text:
            await self._reply(utterance, UtteranceOutcome.IGNORED)
            return
        await self._reply(utterance, UtteranceOutcome.ACCEPTED)

        # 3) 멈춤 명령은 대화로 넘기지 않습니다. 하던 답은 말이 시작될 때 이미 멈췄습니다(VR-21).
        if is_stop_command(text, call_name=self._settings.call_name):
            await self._say_notice(utterance, NOTICE_STOPPED)
            return

        # 4) 앞선 말의 턴이 기록을 마친 뒤에 답을 만듭니다. 대화의 순서가 섞이지 않게 합니다.
        if previous is not None and not previous.done():
            await asyncio.wait([previous])
        await self._answer(utterance, text, transcript.confidence)

    async def _answer(self, utterance: _Utterance, text: str, confidence: float | None) -> None:
        """알아들은 말로 턴을 돌리고, 답의 문장이 나오는 대로 말합니다."""
        # 말로 온 입력은 가장 최근에 쓴 대화에 이어 붙입니다(VO-10).
        try:
            conversation_id = await self._conversations.latest_or_new_conversation_id()
            turn = await self._conversations.prepare_turn(
                conversation_id,
                TurnRequestBody(text=text),
                spoken=SpokenInput(stt_confidence=confidence),
            )
        except ApiError as error:
            logger.info("음성 턴을 시작하지 못했습니다: %s", error.code)
            await self._say_notice(utterance, notice_for_error(error.code))
            return

        speech = self._begin_speech(utterance)
        delivery = _SpokenAnswer(speech)
        utterance.delivery = delivery
        answer_parts: list[str] = []
        self._publish(conversation_id, turn.turn_index, VoiceTurnPhase.HEARD, text, "")
        try:
            events = self._conversations.run_turn(turn, delivery=delivery)
            async with aclosing(events) as stream:
                async for event in stream:
                    if isinstance(event, AnswerDeltaEvent):
                        speech.say(event.text)
                        answer_parts.append(event.text)
                    elif isinstance(event, AnswerRestartedEvent):
                        # 모델이 답을 처음부터 다시 만듭니다. 아직 소리 내지 않은 문장은 버립니다.
                        speech.discard_unsent()
                        answer_parts.clear()
                    else:
                        continue
                    self._publish(
                        conversation_id,
                        turn.turn_index,
                        VoiceTurnPhase.ANSWERING,
                        text,
                        "".join(answer_parts),
                    )
            # 대화 서비스가 턴을 돌리지 못하고 끝냈으면(답하는 중인 대화) 안내를 대신 말합니다.
            if not delivery.is_generation_done:
                await delivery.finish(has_answer=False)
        finally:
            speech.close()
            self._publish(
                conversation_id, turn.turn_index, VoiceTurnPhase.DONE, text, "".join(answer_parts)
            )

    async def _say_notice(self, utterance: _Utterance, text: str) -> None:
        """답 대신 안내 문구를 말합니다. 대화 기록에는 남기지 않습니다."""
        speech = self._begin_speech(utterance)
        speech.say(text, is_recorded=False)
        speech.close()
        await speech.wait()

    def _begin_speech(self, utterance: _Utterance) -> Speech:
        """이 말의 답을 전할 말하기를 시작합니다."""
        return self._speech.begin(
            # 첫 소리가 나면 생각하는 중을 거둡니다. 말하는 중은 말하기 서비스가 보입니다.
            on_started=utterance.thinking.close,
            on_interrupted=lambda: self._cancel_unless_delivering(utterance),
        )

    async def _reply(self, utterance: _Utterance, outcome: UtteranceOutcome) -> None:
        """말을 어떻게 다뤘는지 호스트 에이전트에 알립니다."""
        result = UtteranceResult(utterance_id=utterance.id, outcome=outcome)
        await self._host.send(KIND_UTTERANCE_RESULT, result)

    def _publish(
        self,
        conversation_id: uuid.UUID,
        turn_index: int,
        phase: VoiceTurnPhase,
        user_text: str,
        answer_text: str,
    ) -> None:
        """음성 턴의 지금 모습을 화면에 알립니다. 지나간 모습은 남기지 않습니다."""
        view = VoiceTurnView(
            conversation_id=conversation_id,
            turn_index=turn_index,
            phase=phase,
            user_text=user_text,
            answer_text=answer_text,
        )
        self._stream.publish(EVENT_TURN, view, keep=False)
