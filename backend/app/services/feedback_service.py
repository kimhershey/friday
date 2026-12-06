"""
@file feedback_service.py
@description service 계층(SVC-FB-01) — 답의 평가와 고친 답을 남기고, 거두고, 대화별로 내줍니다(TR-08, TR-09, TR-13).
@module backend.app.services.feedback_service

피드백은 덧붙이기만 합니다. 평가를 바꾸면 새 줄을 더하고, 가장 나중의 줄이 지금의 평가입니다.
수집을 꺼 두면 새 피드백을 받지 않습니다. 밖에서 읽은 글이 든 턴의 피드백에는 확인이 필요하다는
표시를 남겨, 표본을 뽑을 때 사용자의 확인을 거치게 합니다.
"""

import logging
import uuid
from collections.abc import Callable

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.schemas.feedback import (
    CorrectedToolCall,
    FeedbackBody,
    FeedbackList,
    FeedbackSettingsBody,
    FeedbackSettingsView,
    FeedbackView,
)
from harness.messages import Role
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.feedback_repository import FeedbackRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.conversations import MessageRow
from shared.db.tables.feedback import FeedbackEventRow
from shared.domain.auto_score import JUDGE_DEFAULT, JUDGE_SETTING_KEY
from shared.domain.feedback import (
    COLLECTION_SETTING_KEY,
    EXCLUDE_SENSITIVE_TOOLS_DEFAULT,
    EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY,
    NO_TOOL_NAME,
    SCORE_BAD,
    SCORE_GOOD,
    FeedbackKind,
    ReasonTag,
    ScoreOrigin,
)
from shared.domain.tools import RequestChannel
from shared.feedback.sample_sync import SampleSynchronizer

logger = logging.getLogger(__name__)


def corrected_tool_call_of(row: FeedbackEventRow) -> CorrectedToolCall | None:
    """
    피드백의 줄에 남은 올바른 도구 호출을 꺼냅니다(TR-09).

    @param row: 피드백 한 줄
    @returns: 올바른 도구 호출. 남기지 않았으면 None
    """
    if row.corrected_tool_name is None:
        return None
    return CorrectedToolCall(
        name=row.corrected_tool_name, arguments=dict(row.corrected_tool_arguments or {})
    )


def _view(row: FeedbackEventRow) -> FeedbackView:
    """테이블의 줄을 화면용으로 바꿉니다. 거둔 줄은 넘기지 않습니다."""
    return FeedbackView(
        message_id=row.message_id,
        turn_index=row.turn_index,
        kind=FeedbackKind(row.kind),
        score=row.score if row.score is not None else SCORE_BAD,
        origin=ScoreOrigin(row.origin),
        corrected_text=row.corrected_text,
        corrected_tool_call=corrected_tool_call_of(row),
        reason_tags=[ReasonTag(tag) for tag in row.reason_tags],
        needs_review=row.needs_review,
        created_at=row.created_at,
    )


def _is_withdrawn(row: FeedbackEventRow) -> bool:
    return row.kind == FeedbackKind.WITHDRAWAL.value


def _answer_not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "feedback_answer_not_found", "평가할 답이 없습니다")


def _tool_unknown() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "feedback_tool_unknown",
        "올바른 도구로 적은 이름의 도구가 없습니다",
    )


def _collection_off() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT, "feedback_collection_off", "피드백 수집이 꺼져 있습니다"
    )


def _is_answer(row: MessageRow) -> bool:
    """화면에 답으로 보이는 메시지인지 봅니다."""
    return row.role == Role.ASSISTANT.value and bool(row.plain_text.strip())


class FeedbackService:
    """
    피드백 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param collection_default: 사용자가 정한 적이 없을 때 피드백을 모을지(환경변수에서 읽은 값)
    @param sample_sync: 피드백이 바뀔 때 그 답의 학습 표본을 맞추는 일. 넘기지 않으면 기본 규칙을 씁니다.
    @param is_known_tool: 이름이 지금 등록된 도구인지 알려 주는 함수. 올바른 도구 호출의 이름을 확인합니다.
        넘기지 않으면 이름을 확인하지 않습니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        collection_default: bool,
        sample_sync: SampleSynchronizer | None = None,
        is_known_tool: Callable[[str], bool] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._collection_default = collection_default
        self._sample_sync = sample_sync if sample_sync is not None else SampleSynchronizer()
        self._is_known_tool = is_known_tool

    def use_tool_lookup(self, is_known_tool: Callable[[str], bool]) -> None:
        """
        올바른 도구 호출의 이름을 확인할 함수를 잇습니다. 도구 등록부가 이 서비스보다 나중에 만들어져 따로 잇습니다.

        @param is_known_tool: 이름이 지금 등록된 도구인지 알려 주는 함수
        """
        self._is_known_tool = is_known_tool

    # ── 설정 ───────────────────────────────────────────────

    async def get_settings(self) -> FeedbackSettingsView:
        """피드백 설정을 읽습니다. 저장된 값이 없으면 환경변수의 초기값을 씁니다."""
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            collection = await repository.get(COLLECTION_SETTING_KEY)
            exclude_sensitive = await repository.get(EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY)
            auto_judge = await repository.get(JUDGE_SETTING_KEY)
        if not isinstance(collection, bool):
            collection = self._collection_default
        if not isinstance(exclude_sensitive, bool):
            exclude_sensitive = EXCLUDE_SENSITIVE_TOOLS_DEFAULT
        if not isinstance(auto_judge, bool):
            auto_judge = JUDGE_DEFAULT
        return FeedbackSettingsView(
            collection=collection,
            exclude_sensitive_tools=exclude_sensitive,
            auto_judge=auto_judge,
        )

    async def update_settings(self, body: FeedbackSettingsBody) -> FeedbackSettingsView:
        """
        피드백 설정을 바꿉니다. 적지 않은 값과 이미 모은 것은 그대로 둡니다.

        @param body: 바꿀 값
        @returns: 바뀐 뒤의 설정
        """
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            if body.collection is not None:
                await repository.set(COLLECTION_SETTING_KEY, body.collection)
            if body.exclude_sensitive_tools is not None:
                await repository.set(
                    EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY, body.exclude_sensitive_tools
                )
            if body.auto_judge is not None:
                await repository.set(JUDGE_SETTING_KEY, body.auto_judge)
        return await self.get_settings()

    async def collects(self, conversation_id: uuid.UUID) -> bool:
        """
        이 대화의 것을 모아도 되는지 봅니다. 수집을 꺼 두었거나 기록하지 않는 대화면 모으지 않습니다(TR-13).

        @param conversation_id: 대화 번호
        @returns: 모아도 되면 True. 대화가 없어도 False
        """
        settings = await self.get_settings()
        if not settings.collection:
            return False
        async with session_scope(self._session_factory) as session:
            conversation = await ConversationRepository(session).get(conversation_id)
            return conversation is not None and conversation.recorded

    # ── 남기기 ──────────────────────────────────────────────

    async def leave(
        self,
        message_id: uuid.UUID,
        body: FeedbackBody,
        *,
        channel: RequestChannel,
        reviewing: bool = False,
    ) -> FeedbackView:
        """
        답 하나에 평가나 고친 답을 남깁니다. 앞서 남긴 것이 있으면 이것이 대신합니다.

        @param message_id: 답(assistant 메시지)의 번호
        @param body: 평가, 점수, 고친 답 가운데 하나와 이유 태그
        @param channel: 어디서 남겼는지(화면, 음성)
        @param reviewing: 이미 모은 표본을 검토하며 남기는 것인지. 그러면 수집을 꺼 두었어도 받습니다.
        @raises ApiError 수집이 꺼져 있을 때(409), 그런 답이 없을 때(404),
            올바른 도구로 적은 이름의 도구가 없을 때(422)
        """
        if not reviewing:
            await self._require_collection()
        async with session_scope(self._session_factory) as session:
            conversations = ConversationRepository(session)
            message = await conversations.get_message(message_id)
            if message is None or not _is_answer(message):
                raise _answer_not_found()
            # 기록하지 않는 대화의 답에는 남기지 않습니다.
            conversation = await conversations.get(message.conversation_id)
            if conversation is None or not conversation.recorded:
                raise _collection_off()

            # 밖에서 읽은 글이 든 턴은 표본으로 쓰기 전에 확인을 거칩니다.
            read_external = await conversations.turn_read_external(
                message.conversation_id, message.turn_index
            )
            repository = FeedbackRepository(session)
            # 올바른 도구의 이름은 등록된 도구여야 합니다. 앞서 남긴 이름을 그대로 다시 남기는 것은 받습니다.
            previous = await repository.latest_for_message(message_id)
            if not self._accepts_tool(body.corrected_tool_call, previous):
                raise _tool_unknown()
            row = _build_row(message, body, channel=channel, needs_review=read_external)
            saved = await repository.add(row)
            # 같은 트랜잭션에서 이 답의 학습 표본을 맞춥니다.
            await self._sample_sync.sync(session, message)
            return _view(saved)

    async def leave_on_last_answer(
        self, conversation_id: uuid.UUID, body: FeedbackBody, *, channel: RequestChannel
    ) -> FeedbackView:
        """
        대화에서 가장 나중에 한 답에 피드백을 남깁니다. "방금 답 좋았어" 같은 말에 씁니다.

        @param conversation_id: 대화 번호
        @raises ApiError 수집이 꺼져 있을 때(409), 아직 답이 없을 때(404)
        """
        async with session_scope(self._session_factory) as session:
            answer = await ConversationRepository(session).last_answer(conversation_id)
        if answer is None:
            raise _answer_not_found()
        return await self.leave(answer.id, body, channel=channel)

    async def withdraw(self, message_id: uuid.UUID, *, channel: RequestChannel) -> None:
        """
        답 하나에 남긴 피드백을 거둡니다. 남긴 것이 없거나 이미 거뒀으면 아무 일도 하지 않습니다.

        @param message_id: 답의 번호
        @raises ApiError 그런 답이 없을 때(404)
        """
        async with session_scope(self._session_factory) as session:
            message = await ConversationRepository(session).get_message(message_id)
            if message is None or not _is_answer(message):
                raise _answer_not_found()

            repository = FeedbackRepository(session)
            latest = await repository.latest_for_message(message_id)
            if latest is None or _is_withdrawn(latest):
                return
            await repository.add(
                FeedbackEventRow(
                    conversation_id=message.conversation_id,
                    turn_index=message.turn_index,
                    message_id=message.id,
                    kind=FeedbackKind.WITHDRAWAL.value,
                    score=None,
                    origin=latest.origin,
                    corrected_text=None,
                    reason_tags=[],
                    channel=channel.value,
                    needs_review=False,
                )
            )
            # 거둔 답의 학습 표본도 없앱니다.
            await self._sample_sync.sync(session, message)

    # ── 읽기 ───────────────────────────────────────────────

    async def list_for_conversation(self, conversation_id: uuid.UUID) -> FeedbackList:
        """
        대화의 답마다 지금의 피드백을 내줍니다.

        @param conversation_id: 대화 번호
        @raises ApiError 대화가 없을 때(404)
        """
        settings = await self.get_settings()
        async with session_scope(self._session_factory) as session:
            conversation = await ConversationRepository(session).get(conversation_id)
            if conversation is None:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "conversation_not_found", "대화가 없습니다"
                )
            rows = await FeedbackRepository(session).latest_for_conversation(conversation_id)
            items = [_view(row) for row in rows if not _is_withdrawn(row)]
            is_recorded = conversation.recorded
        return FeedbackList(items=items, collection=settings.collection, recorded=is_recorded)

    def _accepts_tool(
        self, tool_call: CorrectedToolCall | None, previous: FeedbackEventRow | None
    ) -> bool:
        """
        올바른 도구로 적은 이름을 받아도 되는지 봅니다.

        @param tool_call: 이번에 적은 올바른 도구 호출. 적지 않았으면 None
        @param previous: 같은 답에 앞서 남긴 피드백. 없으면 None
        @returns: 적지 않았거나, 도구를 부르지 않았어야 한다는 뜻이거나, 등록된 도구이거나,
            앞서 남긴 이름과 같으면 True
        """
        if tool_call is None or tool_call.name == NO_TOOL_NAME:
            return True
        if self._is_known_tool is None or self._is_known_tool(tool_call.name):
            return True
        # 그 사이에 빠진 도구(예: 연결을 끊은 MCP 서버의 도구)라도 이유만 바꿔 다시 남길 수 있게 합니다.
        return previous is not None and previous.corrected_tool_name == tool_call.name

    async def _require_collection(self) -> None:
        """수집이 꺼져 있으면 받지 않습니다(TR-13)."""
        settings = await self.get_settings()
        if not settings.collection:
            raise _collection_off()


def _grade(body: FeedbackBody) -> tuple[FeedbackKind, ScoreOrigin, float]:
    """
    요청에서 종류, 점수의 출처, 원래의 답에 매길 점수를 정합니다.

    고친 답은 원래의 답에 나쁨(0.0)을 매깁니다. 고친 글에 주는 점수 1.0은 표본을 만들 때 붙입니다(TR-09).
    """
    if body.corrected_text is not None:
        return FeedbackKind.CORRECTION, ScoreOrigin.USER_RATING, SCORE_BAD
    if body.score is not None:
        return FeedbackKind.RATING, ScoreOrigin.USER_SCORE, body.score
    if body.rating == "good":
        return FeedbackKind.RATING, ScoreOrigin.USER_RATING, SCORE_GOOD
    return FeedbackKind.RATING, ScoreOrigin.USER_RATING, SCORE_BAD


def _build_row(
    message: MessageRow, body: FeedbackBody, *, channel: RequestChannel, needs_review: bool
) -> FeedbackEventRow:
    """요청을 피드백 한 줄로 바꿉니다."""
    kind, origin, score = _grade(body)
    tool_call = body.corrected_tool_call
    return FeedbackEventRow(
        conversation_id=message.conversation_id,
        turn_index=message.turn_index,
        message_id=message.id,
        kind=kind.value,
        score=score,
        origin=origin.value,
        corrected_text=body.corrected_text,
        corrected_tool_name=tool_call.name if tool_call is not None else None,
        corrected_tool_arguments=dict(tool_call.arguments) if tool_call is not None else None,
        reason_tags=[tag.value for tag in body.reason_tags],
        channel=channel.value,
        needs_review=needs_review,
    )
