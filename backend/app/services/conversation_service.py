"""
@file conversation_service.py
@description 대화(SVC-CONV-02) — 턴 실행기를 불러 답을 만들고, 생성되는 대로 내보내며, 대화를 저장합니다.
@module backend.app.services.conversation_service

턴은 두 걸음으로 나눕니다. `prepare_turn`이 대화, 자리, 추론 서버를 확인해 문제가 있으면
스트림을 열기 전에 오류로 알리고, `run_turn`이 답을 조각으로 내보낸 뒤 저장합니다.
받는 쪽이 도중에 그만두면(멈춤 단추, 창 닫기) 거기까지의 답을 끊긴 답으로 저장합니다.
음성으로 답하는 턴은 실제로 소리 낸 데까지를 저장합니다(VR-19).
"""

import asyncio
import logging
import uuid
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Coroutine,
    Sequence,
)
from contextlib import (
    AbstractContextManager,
    ExitStack,
    aclosing,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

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
    SourceView,
    StopReportView,
    ToolActivityEvent,
    TurnCompletedEvent,
    TurnRequestBody,
    TurnStartedEvent,
    TurnStreamEvent,
)
from backend.app.services.input_record_service import InputRecordService
from backend.app.services.memory_service import MemoryService
from backend.app.services.slot_runtime_service import (
    SlotEmptyError,
    SlotRuntime,
    SlotRuntimeService,
)
from backend.app.services.tool_gateway_service import ActionDialog, ToolGatewayService
from backend.app.services.turn_progress import TurnProgress, stop_note
from backend.app.services.voice_session_service import VoiceSessionService
from harness.context.assembler import ConversationState, TurnInput
from harness.context.compressor import plan_fold
from harness.context.memory import format_facts
from harness.context.situation import InputChannel, Situation
from harness.context.spoken_summary import SpokenSummarizer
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
from harness.messages import (
    BlockKind,
    Message,
    MessageMeta,
    Role,
    Source,
    SourceRef,
    StopReport,
    TextPart,
    Trust,
    assistant_message,
    user_message,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.conversations import ConversationRow
from shared.domain.operating_mode import OPERATING_MODE_LABELS, OperatingMode
from shared.domain.voice import VoiceActivity

logger = logging.getLogger(__name__)

# 사용자가 시켜 기억을 넣거나 지우는 도구. 이 도구를 쓴 턴에서는 기억을 따로 뽑지 않습니다.
_MEMORY_TOOL_NAMES = frozenset({"save_memory", "delete_memory"})

CHAT_SLOT = "chat_main"
_TITLE_LIMIT = 60
# 한 턴에 읽어 오는 지난 메시지 수. 실제로 모델에 넣을 양은 컨텍스트 조립기가 예산으로 정합니다.
_HISTORY_MESSAGES = 400
_VISIBLE_ROLES = (Role.USER, Role.ASSISTANT)


@dataclass(frozen=True)
class SpokenInput:
    """
    말로 들어온 입력의 부가 정보. 이것을 넘기면 턴을 음성 대화로 돌립니다.

    @param stt_confidence: 음성 인식 신뢰도(0~1). 엔진이 알려 주지 않으면 None
    """

    stt_confidence: float | None = None


class AnswerDelivery(Protocol):
    """
    답을 화면 말고 다른 길(음성)로 전하는 쪽의 약속.

    대화 서비스는 이것으로 답이 실제로 어디까지 전해졌는지 알아 그만큼만 기록합니다(VR-19).
    """

    async def finish(self, *, has_answer: bool, sources: Sequence[SourceRef] = ()) -> bool:
        """
        답을 다 만들었을 때 불립니다. 전하는 일이 끝날 때까지 기다립니다.

        @param has_answer: 전할 답이 있었는지. 없으면 전하는 쪽이 안내를 대신할 수 있습니다.
        @param sources: 답을 만들 때 찾아본 웹 자료. 전하는 쪽이 이름을 덧붙여 알릴 수 있습니다.
        @returns: 끝까지 전했으면 True, 도중에 끊겼으면 False
        """
        ...

    def delivered_text(self) -> str:
        """지금까지 실제로 전한 답의 글."""
        ...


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
    @param request_text: 사용자가 한 말. 승인 요청과 활동 기록에 남깁니다.
    """

    conversation_id: uuid.UUID
    turn_id: str
    turn_index: int
    runtime: SlotRuntime
    request: TurnRequest
    title: str
    request_text: str


def _summary(row: ConversationRow) -> ConversationSummary:
    """대화 줄을 목록의 한 줄로 바꿉니다."""
    return ConversationSummary(
        id=row.id,
        title=row.title,
        recorded=row.recorded,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _stop_notice_view(stored: StoredMessage, report: StopReport) -> MessageView:
    """턴을 멈춘 알림을 화면용으로 바꿉니다. 문구는 웹이 고르고, 여기서는 한 일의 이름만 보냅니다."""
    return MessageView(
        id=stored.id,
        role="notice",
        text="",
        source=stored.message.source.value,
        turn_index=stored.message.meta.turn_index or 0,
        interrupted=True,
        stop_report=StopReportView(
            done=list(report.done),
            failed=list(report.failed),
            unfinished=list(report.unfinished),
            skipped=list(report.skipped),
        ),
        created_at=stored.created_at,
    )


def _with_sources(
    messages: tuple[Message, ...], sources: tuple[SourceRef, ...]
) -> tuple[Message, ...]:
    """
    턴의 마지막 답에 찾아본 웹 자료를 붙입니다.

    @param messages: 기록할 메시지
    @param sources: 이 턴에서 도구가 찾아본 웹 자료
    @returns: 마지막 답에 출처를 붙인 메시지. 출처나 답이 없으면 받은 그대로입니다.
    """
    has_final_answer = bool(messages) and messages[-1].role is Role.ASSISTANT
    if not sources or not has_final_answer:
        return messages
    answer = messages[-1]
    meta = answer.meta.model_copy(update={"sources": sources})
    return (*messages[:-1], answer.model_copy(update={"meta": meta}))


@dataclass(frozen=True)
class LastAnswer:
    """
    대화에서 가장 나중에 한 답.

    @param turn_index: 답이 속한 턴의 번호
    @param text: 기록된 답의 글
    """

    turn_index: int
    text: str


def _view(stored: StoredMessage) -> MessageView | None:
    """저장된 메시지를 화면용으로 바꿉니다. 화면에 보이지 않는 메시지는 None입니다."""
    message = stored.message
    if message.meta.stop_report is not None:
        return _stop_notice_view(stored, message.meta.stop_report)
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
        sources=[SourceView(title=source.title, url=source.url) for source in message.meta.sources],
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
    @param tools: 도구 게이트웨이. 넘기면 턴마다 대화와 사용자의 말을 도구 호출에 이어 붙입니다.
    @param input_records: 입력 기록 서비스. 넘기면 대화를 지울 때 그 대화의 실행 기록과 입력의 전문도 지웁니다.
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param call_name: 프라이데이가 사용자를 부르는 이름을 읽는 함수. 넘기지 않으면 이름 없이 말합니다.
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
        tools: ToolGatewayService | None = None,
        input_records: InputRecordService | None = None,
        call_name: Callable[[], Awaitable[str | None]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._call_name = call_name
        self._slot_runtime = slot_runtime
        self._memory = memory
        self._input_records = input_records
        self._voice = voice
        self._tools = tools
        self._timezone = timezone
        self._now = now
        self._busy: set[uuid.UUID] = set()
        # 답을 보낸 뒤에 도는 일(요약, 기억). 대화마다 하나만 돌립니다.
        self._after_turn: dict[uuid.UUID, asyncio.Task[None]] = {}
        # 멈춘 턴을 저장하는 일. 끝날 때까지 들고 있습니다.
        self._stopping: set[asyncio.Task[None]] = set()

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
            # 멈춘 턴은 저장을 마친 뒤에야 답하는 중에서 빠지므로, 화면이 이 값으로 다시 읽을 때를 압니다.
            is_answering = conversation_id in self._busy
            return MessageList(
                conversation=_summary(conversation), items=views, answering=is_answering
            )

    async def delete_conversation(self, conversation_id: uuid.UUID) -> None:
        """
        대화를 지웁니다.

        @raises ApiError 대화가 없거나(404) 답하는 중일 때(409)
        """
        if conversation_id in self._busy:
            raise _busy()
        # 실행 기록과 입력의 전문을 먼저 지웁니다. 대화를 지운 뒤에는 어느 대화의 것인지 알 수 없습니다(TR-13).
        if self._input_records is not None:
            await self._input_records.delete_conversation(conversation_id)
        async with session_scope(self._session_factory) as session:
            if not await ConversationRepository(session).delete(conversation_id):
                raise _not_found()

    async def set_recorded(
        self, conversation_id: uuid.UUID, *, recorded: bool
    ) -> ConversationSummary:
        """
        대화를 기록하지 않는 대화로 정하거나 되돌립니다(TR-13).

        기록하지 않기로 하면 이 대화에 남겨 둔 입력의 전문도 지웁니다.

        @raises ApiError 대화가 없을 때(404)
        """
        async with session_scope(self._session_factory) as session:
            row = await ConversationRepository(session).set_recorded(
                conversation_id, recorded=recorded
            )
            if row is None:
                raise _not_found()
            summary = _summary(row)
        if not recorded and self._input_records is not None:
            await self._input_records.forget_conversation(conversation_id)
        return summary

    async def latest_or_new_conversation_id(self) -> uuid.UUID:
        """
        가장 최근에 쓴 대화의 번호를 내줍니다. 대화가 하나도 없으면 새로 만듭니다.

        말로 들어온 입력은 화면에서 고른 대화가 없으므로 이 대화에 이어 붙입니다(VO-10).
        """
        async with session_scope(self._session_factory) as session:
            repository = ConversationRepository(session)
            rows = await repository.list_recent(limit=1, offset=0)
            if rows:
                return rows[0].id
            return (await repository.create()).id

    async def last_answer(self, conversation_id: uuid.UUID) -> LastAnswer | None:
        """
        대화에서 가장 나중에 한 답을 읽습니다. "다시 말해 줘"에 들려줄 답입니다(VR-13).

        @param conversation_id: 대화 번호
        @returns: 마지막 답. 아직 답이 없으면 None
        """
        async with session_scope(self._session_factory) as session:
            row = await ConversationRepository(session).last_answer(conversation_id)
        if row is None:
            return None
        return LastAnswer(turn_index=row.turn_index, text=row.plain_text)

    async def spoken_summarizer(self) -> SpokenSummarizer | None:
        """
        대화 자리의 모델로 긴 답을 말로 줄이는 요약기를 내줍니다. 기록된 답을 다시 들려줄 때 씁니다.

        @returns: 요약기. 자리에 쓸 수 있는 모델이 없으면 None
        """
        try:
            runtime = await self._slot_runtime.get(CHAT_SLOT)
        except SlotEmptyError:
            return None
        return runtime.spoken_summarizer

    async def restore_cut_answer(
        self, conversation_id: uuid.UUID, turn_index: int, text: str, *, is_complete: bool
    ) -> bool:
        """
        끊긴 답을 이어 말한 뒤, 기록된 답을 실제로 들려준 데까지로 고쳐 적습니다(VR-13, VR-19).

        @param conversation_id: 대화 번호
        @param turn_index: 끊긴 답의 턴 번호
        @param text: 지금까지 들려준 답의 글
        @param is_complete: 답을 끝까지 들려줬는지. 그러면 끊겼다는 표시를 지웁니다.
        @returns: 고쳐 적었으면 True. 그 턴에 끊긴 답이 없으면(대화가 지워졌거나 답이 바뀜) False
        """
        async with session_scope(self._session_factory) as session:
            repository = ConversationRepository(session)
            row = await repository.turn_answer(conversation_id, turn_index)
            if row is None:
                return False
            answer = Message.model_validate(row.content)
            if not answer.meta.was_interrupted:
                return False
            meta = answer.meta.model_copy(
                update={
                    "was_interrupted": not is_complete,
                    "spoken_chars": None if is_complete else len(text),
                }
            )
            restored = answer.model_copy(update={"parts": (TextPart(text=text),), "meta": meta})
            await repository.rewrite_message(row, restored)
        return True

    async def prepare_turn(
        self,
        conversation_id: uuid.UUID,
        body: TurnRequestBody,
        *,
        spoken: SpokenInput | None = None,
    ) -> PreparedTurn:
        """
        턴을 돌리기 전에 대화, 자리, 추론 서버를 확인하고 입력을 조립합니다.

        @param conversation_id: 대화 번호
        @param body: 턴 요청
        @param spoken: 말로 들어온 입력이면 그 부가 정보. 화면에서 온 입력이면 None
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
            # 다른 프로그램에 GPU를 양보하느라 모델이 없는 것은 까닭을 따로 알립니다(NF-03).
            if self._slot_runtime.operating_mode is not OperatingMode.NORMAL:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "gpu_yielded",
                    "다른 프로그램에 GPU를 양보하고 있어 쓸 수 있는 대화 모델이 없습니다",
                ) from error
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

        # 이번 입력을 상황 정보와 함께 메시지로 만듭니다. 말로 온 입력은 답의 형식과 한도가 다릅니다.
        now = self._now()
        is_spoken = spoken is not None
        situation = Situation(
            now=now,
            timezone=self._timezone,
            channel=InputChannel.VOICE if is_spoken else InputChannel(body.channel.value),
            pc_mode=OPERATING_MODE_LABELS[self._slot_runtime.operating_mode],
            user_name=await self._call_name() if self._call_name is not None else None,
        )
        turn_input = TurnInput(
            text=body.text,
            situation=situation,
            source=Source.VOICE if is_spoken else Source.SCREEN,
            stt_confidence=spoken.stt_confidence if spoken is not None else None,
        )
        input_message = runtime.assembler.build_input_message(
            turn_input, turn_index=turn_index, created_at=now
        )
        turn_id = uuid.uuid4().hex
        request = TurnRequest(
            turn_id=turn_id,
            mode=ExecutionMode.VOICE_CHAT if is_spoken else ExecutionMode.SCREEN_CHAT,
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
            request_text=body.text,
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

    def _cut_answer(self, turn: PreparedTurn, partial_answer: str, *, was_spoken: bool) -> Message:
        """끊긴 답의 메시지를 만듭니다. 소리로 전하던 답이면 소리 낸 글자 수도 남깁니다."""
        meta = MessageMeta(
            created_at=self._now(),
            turn_index=turn.turn_index,
            was_interrupted=True,
            spoken_chars=len(partial_answer) if was_spoken else None,
        )
        return assistant_message(partial_answer, meta=meta)

    def _stop_notice(self, turn: PreparedTurn, report: StopReport) -> Message:
        """
        턴을 멈춘 알림을 만듭니다. 멈춘 턴의 도구 호출과 결과는 기록에 남기지 않으므로,
        다음 턴의 모델과 화면이 이 알림으로 어디까지 했는지 압니다(AG-03).
        """
        meta = MessageMeta(created_at=self._now(), turn_index=turn.turn_index, stop_report=report)
        block = TextPart(text=stop_note(report), block=BlockKind.EVENT)
        return user_message("", source=Source.SYSTEM_EVENT, blocks=(block,), meta=meta)

    async def _save_interrupted(
        self,
        turn: PreparedTurn,
        partial_answer: str,
        *,
        was_spoken: bool,
        report: StopReport | None,
    ) -> None:
        """
        받는 쪽이 도중에 그만둔 턴을 저장합니다. 거기까지의 답은 끊긴 답으로 남깁니다.

        @param report: 멈출 때까지 도구로 한 일. 도구를 쓰지 않은 턴이면 None
        """
        messages: list[Message] = [turn.request.input_message]
        if partial_answer.strip():
            messages.append(self._cut_answer(turn, partial_answer, was_spoken=was_spoken))
        if report is not None:
            messages.append(self._stop_notice(turn, report))
        await self._save_turn(turn, tuple(messages))

    def _finish_stopped_turn(
        self, conversation_id: uuid.UUID, saving: Coroutine[Any, Any, None]
    ) -> asyncio.Task[None]:
        """
        멈춘 턴의 저장을 따로 띄우고, 저장이 끝난 뒤에야 대화를 답하는 중에서 뺍니다.

        기다리는 쪽이 다시 취소돼도 저장은 끝까지 가고, 그동안 화면은 답하는 중으로 압니다.
        저장이 끝나기 전에 다음 턴이 시작해 기록의 순서가 섞이는 일도 막습니다.

        @param conversation_id: 대화 번호
        @param saving: 멈춘 턴을 저장하는 일
        @returns: 저장하는 일. 끝나면 대화가 답하는 중에서 빠집니다.
        """
        task = asyncio.create_task(saving)
        self._stopping.add(task)

        def release(done: asyncio.Task[None]) -> None:
            self._stopping.discard(done)
            self._busy.discard(conversation_id)
            if not done.cancelled() and done.exception() is not None:
                logger.error("멈춘 턴을 저장하지 못했습니다", exc_info=done.exception())

        task.add_done_callback(release)
        return task

    def _cut_to_delivered(
        self, turn: PreparedTurn, result: TurnResult, delivered: str
    ) -> tuple[Message, ...]:
        """
        다 만든 답이 전하는 도중에 끊겼을 때, 기록할 메시지에서 마지막 답을 전한 데까지로 줄입니다.

        @param result: 턴의 결과
        @param delivered: 실제로 전한 답의 글
        @returns: 기록할 메시지. 전한 것이 없으면 마지막 답을 뺍니다.
        """
        messages = list(result.new_messages)
        # 마지막 메시지가 사용자에게 전하던 답입니다. 그 앞의 도구 호출과 결과는 그대로 둡니다.
        has_final_answer = bool(messages) and messages[-1].role is Role.ASSISTANT
        if has_final_answer:
            messages.pop()
        if delivered.strip():
            messages.append(self._cut_answer(turn, delivered, was_spoken=True))
        return tuple(messages)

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
        # 기억 도구로 기억을 넣거나 지운 턴은 사용자가 무엇을 기억할지 직접 정한 것입니다. 여기서 또 뽑으면
        # "생일은 3월 5일입니다"와 "생일은 3월 5일이다"처럼 같은 사실이 말만 바뀌어 겹쳐 쌓이고, 지워 달라고 한
        # 사실이 다른 글로 되살아납니다.
        if any(
            call.name in _MEMORY_TOOL_NAMES
            for message in result.new_messages
            for call in message.tool_calls
        ):
            return
        has_external_content = any(
            message.trust is Trust.UNTRUSTED for message in result.new_messages
        )
        # 도구로 일을 한 턴의 답은 그 일의 결과("파일을 만들었습니다")라 기억할 사실이 아닙니다.
        # 사용자의 말에서만 뽑아, 턴마다 시킨 일이 기억으로 쌓이지 않게 합니다.
        used_tools = any(message.role is Role.TOOL for message in result.new_messages)
        assistant_text = "" if used_tools else result.answer
        await self._memory.remember_exchange(
            extractor=turn.runtime.fact_extractor,
            conversation_id=turn.conversation_id,
            user_text=turn.request.input_message.plain_text,
            assistant_text=assistant_text,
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
        tasks = [*self._after_turn.values(), *self._stopping]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _completed_event(
        self, turn: PreparedTurn, result: TurnResult, messages: tuple[Message, ...]
    ) -> TurnCompletedEvent:
        """
        턴의 결과를 저장하고 마지막 사건을 만듭니다.

        @param messages: 기록할 메시지. 답이 끝까지 전해졌으면 턴의 결과 그대로입니다.
        """
        stored = await self._save_turn(turn, messages)
        views = [view for view in map(_view, stored) if view is not None]
        user_view = next((view for view in views if view.role == "user"), None)
        assistant_view = next((view for view in reversed(views) if view.role == "assistant"), None)
        return TurnCompletedEvent(
            outcome=result.outcome.value,
            stop_reason=result.stop_reason.value if result.stop_reason is not None else None,
            user_message=user_view,
            assistant_message=assistant_view,
        )

    async def run_turn(
        self,
        turn: PreparedTurn,
        *,
        delivery: AnswerDelivery | None = None,
        dialog: ActionDialog | None = None,
        progress: TurnProgress | None = None,
    ) -> AsyncGenerator[TurnStreamEvent]:
        """
        턴을 돌려 사건을 차례로 내줍니다. 마지막 사건은 `turn.completed`입니다.

        @param turn: `prepare_turn`이 만든 턴
        @param delivery: 답을 음성으로 전하는 쪽. 넘기면 다 전할 때까지 기다렸다가,
            실제로 전한 데까지만 기록합니다. 화면으로만 답하는 턴은 None
        @param dialog: 도구를 수행하기 전에 사용자와 말을 주고받는 쪽. 음성 턴이 넘깁니다.
        @param progress: 도구로 어디까지 했는지 적어 둘 곳. 넘기면 부른 쪽도 읽을 수 있습니다.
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
        steps = progress if progress is not None else TurnProgress()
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
            async with (
                self._tool_turn(turn, dialog, steps),
                aclosing(turn.runtime.runner.run(turn.request)) as events,
            ):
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
                            type="tool.started",
                            call_id=event.call.id,
                            name=event.call.name,
                            title=self._tool_title(event.call.name),
                        )
                    elif isinstance(event, ToolFinished):
                        yield ToolActivityEvent(
                            type="tool.finished", call_id=event.call_id, is_error=event.is_error
                        )
                    elif isinstance(event, TurnCompleted):
                        result = event.result
                        messages = result.new_messages
                        # 음성으로 전하는 답은 다 소리 낼 때까지 기다리고, 끊겼으면 소리 낸 데까지만 남깁니다.
                        sources = tuple(steps.sources)
                        if delivery is not None:
                            has_answer = bool(result.answer.strip())
                            was_delivered = await delivery.finish(
                                has_answer=has_answer, sources=sources
                            )
                            if not was_delivered:
                                messages = self._cut_to_delivered(
                                    turn, result, delivery.delivered_text()
                                )
                        # 웹에서 찾아본 답에는 출처를 붙여, 답 아래에 보이게 합니다(WB-01).
                        messages = _with_sources(messages, sources)
                        final = await self._completed_event(turn, result, messages)
                        completed = True
                        self._schedule_after_turn(turn, result)
                        yield final
        finally:
            thinking.close()
            if completed:
                self._busy.discard(turn.conversation_id)
            else:
                was_spoken = delivery is not None
                partial = delivery.delivered_text() if delivery else "".join(answer_parts)
                saving = self._save_interrupted(
                    turn, partial, was_spoken=was_spoken, report=steps.report()
                )
                await asyncio.shield(self._finish_stopped_turn(turn.conversation_id, saving))

    @asynccontextmanager
    async def _tool_turn(
        self, turn: PreparedTurn, dialog: ActionDialog | None, progress: TurnProgress
    ) -> AsyncIterator[None]:
        """턴이 도는 동안 도구 게이트웨이에 대화와 사용자의 말, 말로 묻는 길, 진행을 적을 곳을 알려 둡니다."""
        if self._tools is None:
            yield
            return
        with self._tools.turn(
            turn.turn_id,
            conversation_id=turn.conversation_id,
            request_text=turn.request_text,
            dialog=dialog,
            progress=progress,
        ):
            yield

    def _tool_title(self, name: str) -> str:
        """도구의 화면에 보이는 이름을 내줍니다. 게이트웨이가 없으면 받은 이름 그대로입니다."""
        if self._tools is None:
            return name
        return self._tools.title_of(name)

    def _thinking(self) -> AbstractContextManager[None]:
        """음성 세션에 생각하는 중임을 알리는 구간을 만듭니다. 음성 세션이 없으면 아무 일도 하지 않습니다."""
        if self._voice is None:
            return nullcontext()
        return self._voice.activity(VoiceActivity.THINKING)


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "conversation_not_found", "대화가 없습니다")


def _busy() -> ApiError:
    return ApiError(status.HTTP_409_CONFLICT, "conversation_busy", "이 대화는 지금 답하는 중입니다")
