"""
@file conversation_service.py
@description 대화(SVC-CONV-02) — 턴 실행기를 불러 답을 만들고, 생성되는 대로 내보내며, 대화를 저장합니다.
@module backend.app.services.conversation_service

턴은 두 걸음으로 나눕니다. `prepare_turn`이 대화, 자리, 추론 서버를 확인해 문제가 있으면
스트림을 열기 전에 오류로 알리고, `run_turn`이 답을 조각으로 내보낸 뒤 저장합니다.
받는 쪽이 도중에 그만두면(멈춤 단추, 창 닫기) 거기까지의 답을 끊긴 답으로 저장합니다.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractContextManager, ExitStack, aclosing, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.ports.chat_engines import EngineState
from backend.app.repositories.conversation_repository import (
    ConversationRepository,
    StoredMessage,
)
from backend.app.schemas.conversations import (
    AnswerDeltaEvent,
    AnswerRestartedEvent,
    ConversationList,
    ConversationSummary,
    MessageList,
    MessageView,
    ReasoningDeltaEvent,
    ToolActivityEvent,
    TurnCompletedEvent,
    TurnRequestBody,
    TurnStartedEvent,
    TurnStreamEvent,
)
from backend.app.services.memory_service import MemoryService
from backend.app.services.slot_runtime_service import (
    SlotEmptyError,
    SlotRuntime,
    SlotRuntimeService,
)
from backend.app.services.voice_session_service import VoiceSessionService
from harness.context.assembler import ConversationState, TurnInput
from harness.context.compressor import plan_fold
from harness.context.memory import format_facts
from harness.context.situation import InputChannel, Situation
from harness.loop.modes import ExecutionMode
from harness.loop.trace import TurnOutcome
from harness.loop.turn_runner import (
    AnswerDelta,
    AnswerRestarted,
    ReasoningChunk,
    ToolFinished,
    ToolStarted,
    TurnCompleted,
    TurnRequest,
    TurnResult,
)
from harness.messages import Message, MessageMeta, Role, Source, Trust, assistant_message
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.conversations import ConversationRow
from shared.domain.operating_mode import OPERATING_MODE_LABELS
from shared.domain.voice import VoiceActivity

logger = logging.getLogger(__name__)

CHAT_SLOT = "chat_main"
_TITLE_LIMIT = 60
# 한 턴에 읽어 오는 지난 메시지 수. 실제로 모델에 넣을 양은 컨텍스트 조립기가 예산으로 정합니다.
_HISTORY_MESSAGES = 400
_VISIBLE_ROLES = (Role.USER, Role.ASSISTANT)


@dataclass(frozen=True)
class PreparedTurn:
    """
    확인을 마친 턴. `run_turn`에 그대로 넘깁니다.

    @param conversation_id: 대화 번호
    @param turn_id: 턴 번호
    @param turn_index: 대화 안에서의 턴 번호
    @param runtime: 자리의 실행 구성
    @param request: 턴 실행기에 넘길 요청
    @param title: 대화에 제목이 없을 때 붙일 제목
    """

    conversation_id: uuid.UUID
    turn_id: str
    turn_index: int
    runtime: SlotRuntime
    request: TurnRequest
    title: str


def _summary(row: ConversationRow) -> ConversationSummary:
    """대화 줄을 목록의 한 줄로 바꿉니다."""
    return ConversationSummary(
        id=row.id, title=row.title, created_at=row.created_at, updated_at=row.updated_at
    )


def _view(stored: StoredMessage) -> MessageView | None:
    """저장된 메시지를 화면용으로 바꿉니다. 화면에 보이지 않는 메시지는 None입니다."""
    message = stored.message
    text = message.plain_text
    if message.role not in _VISIBLE_ROLES or not text.strip():
        return None
    return MessageView(
        id=stored.id,
        role="user" if message.role is Role.USER else "assistant",
        text=text,
        reasoning=message.reasoning,
        source=message.source.value,
        turn_index=message.meta.turn_index or 0,
        interrupted=message.meta.was_interrupted,
        created_at=stored.created_at,
    )


def _title_from(text: str) -> str:
    """사용자의 첫 말로 대화의 제목을 만듭니다."""
    single_line = " ".join(text.split())
    return single_line[:_TITLE_LIMIT]


class ConversationService:
    """
    대화 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param slot_runtime: 자리 이름으로 턴 실행기를 내주는 서비스
    @param memory: 장기 기억 서비스
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        slot_runtime: SlotRuntimeService,
        memory: MemoryService,
        timezone: str,
        voice: VoiceSessionService | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._slot_runtime = slot_runtime
        self._memory = memory
        self._voice = voice
        self._timezone = timezone
        self._now = now
        self._busy: set[uuid.UUID] = set()
        # 답을 보낸 뒤에 도는 일(요약, 기억). 대화마다 하나만 돌립니다.
        self._after_turn: dict[uuid.UUID, asyncio.Task[None]] = {}

    async def create_conversation(self) -> ConversationSummary:
        """빈 대화를 만듭니다."""
        async with session_scope(self._session_factory) as session:
            return _summary(await ConversationRepository(session).create())

    async def list_conversations(self, *, limit: int, offset: int) -> ConversationList:
        """대화를 최근에 쓴 것부터 내줍니다."""
        async with session_scope(self._session_factory) as session:
            rows = await ConversationRepository(session).list_recent(limit=limit, offset=offset)
            return ConversationList(items=[_summary(row) for row in rows])

    async def get_messages(self, conversation_id: uuid.UUID) -> MessageList:
        """
        대화의 메시지를 화면용으로 내줍니다.

        @raises ApiError 대화가 없을 때(404)
        """
        async with session_scope(self._session_factory) as session:
            repository = ConversationRepository(session)
            conversation = await repository.get(conversation_id)
            if conversation is None:
                raise _not_found()
            stored = await repository.list_messages(conversation_id)
            views = [view for view in map(_view, stored) if view is not None]
            return MessageList(conversation=_summary(conversation), items=views)

    async def delete_conversation(self, conversation_id: uuid.UUID) -> None:
        """
        대화를 지웁니다.

        @raises ApiError 대화가 없거나(404) 답하는 중일 때(409)
        """
        if conversation_id in self._busy:
            raise _busy()
        async with session_scope(self._session_factory) as session:
            if not await ConversationRepository(session).delete(conversation_id):
                raise _not_found()

    async def prepare_turn(self, conversation_id: uuid.UUID, body: TurnRequestBody) -> PreparedTurn:
        """
        턴을 돌리기 전에 대화, 자리, 추론 서버를 확인하고 입력을 조립합니다.

        @param conversation_id: 대화 번호
        @param body: 턴 요청
        @raises ApiError 대화가 없을 때(404), 답하는 중일 때(409),
            자리에 모델이 없을 때(409), 추론 서버가 준비되지 않았을 때(503)
        """
        if conversation_id in self._busy:
            raise _busy()

        # 대화와 지난 메시지를 읽습니다.
        async with session_scope(self._session_factory) as session:
            repository = ConversationRepository(session)
            conversation = await repository.get(conversation_id)
            if conversation is None:
                raise _not_found()
            turn_index = conversation.next_turn_index
            summary = conversation.summary
            # 요약에 들어간 앞부분은 다시 보내지 않습니다.
            stored = await repository.list_messages(
                conversation_id, last=_HISTORY_MESSAGES, from_turn=conversation.summarized_turns
            )

        # 자리의 실행 구성과 추론 서버의 상태를 확인합니다.
        try:
            runtime = await self._slot_runtime.get(CHAT_SLOT)
        except SlotEmptyError as error:
            raise ApiError(status.HTTP_409_CONFLICT, "slot_empty", str(error)) from error
        engine_state = await self._slot_runtime.engine_state(runtime)
        if engine_state is EngineState.LOADING:
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE, "engine_loading", "모델을 올리는 중입니다"
            )
        if engine_state is EngineState.DOWN:
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "engine_unavailable",
                "추론 서버에 접속할 수 없습니다",
            )

        # 기억한 사실을 최신 것부터 예산 안에서 모두 붙입니다(관련도 검색 없음).
        user_summary = format_facts(
            await self._memory.recall_facts(),
            counter=runtime.counter,
            max_tokens=runtime.spec.context.memory_summary,
        )

        # 이번 입력을 상황 정보와 함께 메시지로 만듭니다.
        now = self._now()
        situation = Situation(
            now=now,
            timezone=self._timezone,
            channel=InputChannel(body.channel.value),
            pc_mode=OPERATING_MODE_LABELS[self._slot_runtime.operating_mode],
        )
        turn_input = TurnInput(text=body.text, situation=situation, source=Source.SCREEN)
        input_message = runtime.assembler.build_input_message(
            turn_input, turn_index=turn_index, created_at=now
        )
        turn_id = uuid.uuid4().hex
        request = TurnRequest(
            turn_id=turn_id,
            mode=ExecutionMode.SCREEN_CHAT,
            input_message=input_message,
            state=ConversationState(
                history=[item.message for item in stored],
                user_summary=user_summary,
                conversation_summary=summary,
            ),
            conversation_id=str(conversation_id),
            reasoning=body.reasoning,
        )
        return PreparedTurn(
            conversation_id=conversation_id,
            turn_id=turn_id,
            turn_index=turn_index,
            runtime=runtime,
            request=request,
            title=_title_from(body.text),
        )

    async def _save_turn(
        self, turn: PreparedTurn, messages: tuple[Message, ...]
    ) -> list[StoredMessage]:
        """턴의 메시지를 대화에 더합니다. 대화가 도중에 지워졌으면 저장하지 않습니다."""
        try:
            async with session_scope(self._session_factory) as session:
                return await ConversationRepository(session).append_turn(
                    turn.conversation_id, messages, turn_index=turn.turn_index, title=turn.title
                )
        except LookupError:
            logger.info("답하는 사이에 대화가 지워져 저장하지 않았습니다")
            return []

    async def _save_interrupted(self, turn: PreparedTurn, partial_answer: str) -> None:
        """받는 쪽이 도중에 그만둔 턴을 저장합니다. 거기까지의 답은 끊긴 답으로 남깁니다."""
        messages: list[Message] = [turn.request.input_message]
        if partial_answer.strip():
            meta = MessageMeta(
                created_at=self._now(), turn_index=turn.turn_index, was_interrupted=True
            )
            messages.append(assistant_message(partial_answer, meta=meta))
        await self._save_turn(turn, tuple(messages))

    async def _compress(self, conversation_id: uuid.UUID, runtime: SlotRuntime) -> None:
        """
        최근 대화가 자리를 넘었으면 오래된 턴을 요약으로 접습니다(HRN-CTX-02).

        @param conversation_id: 대화 번호
        @param runtime: 이 대화가 쓰는 자리의 실행 구성
        """
        # 요약에 들어가지 않은 메시지를 읽습니다.
        async with session_scope(self._session_factory) as session:
            repository = ConversationRepository(session)
            conversation = await repository.get(conversation_id)
            if conversation is None:
                return
            previous_summary = conversation.summary
            summarized_turns = conversation.summarized_turns
            stored = await repository.list_messages(
                conversation_id, last=_HISTORY_MESSAGES, from_turn=summarized_turns
            )

        # 어디까지 접을지 정합니다. 아직 자리가 남았으면 아무것도 하지 않습니다.
        plan = plan_fold(
            [item.message for item in stored],
            count=runtime.assembler.message_tokens,
            capacity=runtime.assembler.recent_capacity(),
            keep_ratio=runtime.spec.compression.keep_ratio,
        )
        if plan is None:
            return

        # 모델에게 요약시킵니다. 실패하면 이전 요약을 그대로 두고 다음 턴 뒤에 다시 해 봅니다.
        new_summary = await runtime.summarizer.summarize(previous_summary, plan.messages)
        if new_summary is None:
            logger.warning("대화 요약을 만들지 못했습니다: %s", conversation_id)
            return

        folded_until = stored[len(plan.messages) - 1].turn_index + 1
        async with session_scope(self._session_factory) as session:
            was_saved = await ConversationRepository(session).set_summary(
                conversation_id,
                summary=new_summary,
                summarized_turns=folded_until,
                expected_turns=summarized_turns,
            )
        if was_saved:
            logger.info(
                "대화의 앞부분을 요약으로 접었습니다: %s (%d번째 턴까지)",
                conversation_id,
                folded_until,
            )

    async def _remember(self, turn: PreparedTurn, result: TurnResult) -> None:
        """끝까지 답한 턴에서 오래 기억할 사실을 뽑아 넣습니다(CH-05)."""
        if result.outcome is not TurnOutcome.COMPLETED:
            return
        has_external_content = any(
            message.trust is Trust.UNTRUSTED for message in result.new_messages
        )
        await self._memory.remember_exchange(
            extractor=turn.runtime.fact_extractor,
            conversation_id=turn.conversation_id,
            user_text=turn.request.input_message.plain_text,
            assistant_text=result.answer,
            has_external_content=has_external_content,
        )

    def _schedule_after_turn(self, turn: PreparedTurn, result: TurnResult) -> None:
        """
        답을 다 보낸 뒤에 할 일(요약, 기억)을 따로 띄웁니다. 같은 대화의 일이 돌고 있으면 띄우지 않습니다.
        """
        conversation_id = turn.conversation_id
        if conversation_id in self._after_turn:
            return

        async def run() -> None:
            # 답과 따로 도는 일이라, 하나가 실패해도 대화와 나머지 일은 이어집니다.
            try:
                await self._compress(conversation_id, turn.runtime)
            except Exception:
                logger.exception("대화 요약 작업이 실패했습니다: %s", conversation_id)
            try:
                await self._remember(turn, result)
            except Exception:
                logger.exception("기억 작업이 실패했습니다: %s", conversation_id)
            finally:
                self._after_turn.pop(conversation_id, None)

        self._after_turn[conversation_id] = asyncio.create_task(run())

    async def drain(self) -> None:
        """답 뒤에 도는 일이 끝나기를 기다립니다. 앱을 끝낼 때와 테스트에서 씁니다."""
        tasks = list(self._after_turn.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _completed_event(self, turn: PreparedTurn, result: TurnResult) -> TurnCompletedEvent:
        """턴의 결과를 저장하고 마지막 사건을 만듭니다."""
        stored = await self._save_turn(turn, result.new_messages)
        views = [view for view in map(_view, stored) if view is not None]
        user_view = next((view for view in views if view.role == "user"), None)
        assistant_view = next((view for view in reversed(views) if view.role == "assistant"), None)
        return TurnCompletedEvent(
            outcome=result.outcome.value,
            stop_reason=result.stop_reason.value if result.stop_reason is not None else None,
            user_message=user_view,
            assistant_message=assistant_view,
        )

    async def run_turn(self, turn: PreparedTurn) -> AsyncGenerator[TurnStreamEvent]:
        """
        턴을 돌려 사건을 차례로 내줍니다. 마지막 사건은 `turn.completed`입니다.

        @param turn: `prepare_turn`이 만든 턴
        """
        # 같은 대화에 두 턴이 겹치면 순서가 섞이므로, 뒤에 온 턴은 돌리지 않습니다.
        if turn.conversation_id in self._busy:
            yield TurnCompletedEvent(
                outcome=TurnOutcome.FAILED.value, stop_reason="conversation_busy"
            )
            return
        self._busy.add(turn.conversation_id)

        answer_parts: list[str] = []
        completed = False
        # 답의 첫 글자가 나올 때까지 화면의 마크에 생각하는 중으로 보입니다.
        thinking = ExitStack()
        try:
            thinking.enter_context(self._thinking())
            yield TurnStartedEvent(
                turn_id=turn.turn_id,
                conversation_id=turn.conversation_id,
                turn_index=turn.turn_index,
                model_name=turn.runtime.model_name,
            )
            async with aclosing(turn.runtime.runner.run(turn.request)) as events:
                async for event in events:
                    if isinstance(event, AnswerDelta):
                        thinking.close()
                        answer_parts.append(event.text)
                        yield AnswerDeltaEvent(text=event.text)
                    elif isinstance(event, ReasoningChunk):
                        yield ReasoningDeltaEvent(text=event.text)
                    elif isinstance(event, AnswerRestarted):
                        # 답을 버리고 다시 만드는 동안은 다시 생각하는 중입니다.
                        thinking.close()
                        thinking.enter_context(self._thinking())
                        answer_parts.clear()
                        yield AnswerRestartedEvent()
                    elif isinstance(event, ToolStarted):
                        yield ToolActivityEvent(
                            type="tool.started", call_id=event.call.id, name=event.call.name
                        )
                    elif isinstance(event, ToolFinished):
                        yield ToolActivityEvent(
                            type="tool.finished", call_id=event.call_id, is_error=event.is_error
                        )
                    elif isinstance(event, TurnCompleted):
                        final = await self._completed_event(turn, event.result)
                        completed = True
                        self._schedule_after_turn(turn, event.result)
                        yield final
        finally:
            thinking.close()
            if not completed:
                await asyncio.shield(self._save_interrupted(turn, "".join(answer_parts)))
            self._busy.discard(turn.conversation_id)

    def _thinking(self) -> AbstractContextManager[None]:
        """음성 세션에 생각하는 중임을 알리는 구간을 만듭니다. 음성 세션이 없으면 아무 일도 하지 않습니다."""
        if self._voice is None:
            return nullcontext()
        return self._voice.activity(VoiceActivity.THINKING)


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "conversation_not_found", "대화가 없습니다")


def _busy() -> ApiError:
    return ApiError(status.HTTP_409_CONFLICT, "conversation_busy", "이 대화는 지금 답하는 중입니다")
