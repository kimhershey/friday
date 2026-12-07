"""
@file sample_service.py
@description service 계층(SVC-FB-05) — 학습 표본을 상태별로 내주고, 검토 화면의 결정을 적용합니다(TR-11).
@module backend.app.services.sample_service

표본은 피드백이 바뀔 때 저절로 생기고 맞춰집니다(sample_sync). 여기서는 사용자가 검토 화면에서
확정, 제외, 평가 문항으로 보내기, 다시 후보로 돌리기를 고른 것을 남깁니다. 사용자가 정한 상태는
피드백이 바뀌어도 지킵니다.
"""

import uuid
from collections.abc import Sequence

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.errors import ApiError
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.schemas.feedback import FeedbackBody
from backend.app.schemas.samples import SampleCounts, SampleDecisionBody, SampleList, SampleView
from backend.app.services.feedback_service import FeedbackService, corrected_tool_call_of
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.feedback_repository import FeedbackRepository
from shared.db.repositories.sample_repository import SampleRepository
from shared.db.tables.conversations import MessageRow
from shared.db.tables.feedback import FeedbackEventRow, TrainingSampleRow
from shared.domain.auto_score import AutoSignal
from shared.domain.feedback import (
    ExclusionReason,
    FeedbackKind,
    ReasonTag,
    SampleDecider,
    SampleStatus,
    ScoreOrigin,
)
from shared.domain.tools import RequestChannel
from shared.feedback.sample_rules import is_eligible

# 학습 묶음이나 평가 문항에 들어가는 상태. 정답으로 쓸 글이 있어야 옮길 수 있습니다.
_STATUSES_NEEDING_ANSWER = frozenset({SampleStatus.CONFIRMED, SampleStatus.EVAL})


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "training_sample_not_found", "표본이 없습니다")


def _needs_correction() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "sample_needs_correction",
        "점수가 낮은 답은 고친 답을 적어야 확정할 수 있습니다",
    )


def _known_signals(row: FeedbackEventRow | None) -> list[AutoSignal]:
    """자동 점수의 줄에 적힌 신호 가운데 아는 것만 내줍니다."""
    if row is None:
        return []
    known = {signal.value for signal in AutoSignal}
    return [AutoSignal(value) for value in row.signals if value in known]


def _view(
    sample: TrainingSampleRow,
    *,
    answer: MessageRow,
    question: str,
    feedback: FeedbackEventRow,
    auto: FeedbackEventRow | None,
) -> SampleView:
    """
    표본의 줄에 질문, 답, 피드백을 붙여 화면용으로 바꿉니다.

    @param feedback: 표본을 정하는 줄(사용자가 남긴 것, 없으면 자동 점수)
    @param auto: 가장 나중의 자동 점수. 없으면 None
    """
    reason = sample.exclusion_reason
    return SampleView(
        id=sample.id,
        message_id=sample.message_id,
        conversation_id=sample.conversation_id,
        status=SampleStatus(sample.status),
        decided_by=SampleDecider(sample.decided_by),
        score=sample.score,
        origin=ScoreOrigin(feedback.origin),
        kind=FeedbackKind(feedback.kind),
        question=question,
        answer=answer.plain_text,
        corrected_text=feedback.corrected_text,
        corrected_tool_call=corrected_tool_call_of(feedback),
        reason_tags=[ReasonTag(tag) for tag in feedback.reason_tags],
        needs_review=sample.needs_review,
        can_confirm=is_eligible(score=sample.score, has_correction=sample.has_correction),
        exclusion_reason=ExclusionReason(reason) if reason is not None else None,
        signals=_known_signals(auto),
        auto_score=auto.score if auto is not None else None,
        auto_origin=ScoreOrigin(auto.origin) if auto is not None else None,
        judge_reason=auto.judge_reason if auto is not None else None,
        answered_at=answer.created_at,
        updated_at=sample.updated_at,
    )


async def _views(session: AsyncSession, samples: Sequence[TrainingSampleRow]) -> list[SampleView]:
    """표본 여러 개의 질문, 답, 피드백을 한 번에 읽어 화면용으로 바꿉니다."""
    message_ids = [sample.message_id for sample in samples]
    turns = [(sample.conversation_id, sample.turn_index) for sample in samples]
    conversations = ConversationRepository(session)
    answers = await conversations.get_messages(message_ids)
    questions = await conversations.turn_questions(turns)
    repository = FeedbackRepository(session)
    feedback = await repository.deciding_for_messages(message_ids)
    auto_scores = await repository.latest_auto_for_messages(message_ids)

    views: list[SampleView] = []
    for sample in samples:
        answer = answers.get(sample.message_id)
        deciding = feedback.get(sample.message_id)
        # 답이나 피드백이 사라진 표본은 보여 줄 것이 없습니다.
        if answer is None or deciding is None:
            continue
        question = questions.get((sample.conversation_id, sample.turn_index), "")
        views.append(
            _view(
                sample,
                answer=answer,
                question=question,
                feedback=deciding,
                auto=auto_scores.get(sample.message_id),
            )
        )
    return views


class SampleService:
    """
    학습 표본 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param feedback: 피드백 서비스. 검토하며 적은 고친 답을 남길 때 씁니다.
    """

    def __init__(self, *, session_factory: SessionFactory, feedback: FeedbackService) -> None:
        self._session_factory = session_factory
        self._feedback = feedback

    async def list_samples(
        self, statuses: Sequence[SampleStatus], *, limit: int, offset: int
    ) -> SampleList:
        """
        고른 상태의 표본과 상태마다의 수를 내줍니다.

        @param statuses: 볼 상태들. 비어 있으면 표본은 없이 수만 내줍니다.
        @param limit: 한 번에 내줄 수
        @param offset: 건너뛸 수
        """
        async with session_scope(self._session_factory) as session:
            repository = SampleRepository(session)
            rows: Sequence[TrainingSampleRow] = []
            if statuses:
                rows = await repository.list_by_status(statuses, limit=limit, offset=offset)
            items = await _views(session, rows)
            counts = await repository.count_by_status()
        return SampleList(
            items=items,
            counts=SampleCounts(
                candidate=counts[SampleStatus.CANDIDATE],
                confirmed=counts[SampleStatus.CONFIRMED],
                excluded=counts[SampleStatus.EXCLUDED],
                eval=counts[SampleStatus.EVAL],
            ),
        )

    async def decide(self, sample_id: uuid.UUID, body: SampleDecisionBody) -> SampleView:
        """
        검토 화면의 결정을 표본에 남깁니다.

        @param sample_id: 표본의 번호
        @param body: 옮길 상태와, 있으면 고친 답
        @raises ApiError 표본이 없을 때(404), 점수가 낮은 답을 고친 답 없이 확정하려 할 때(409)
        """
        # 고친 답을 적었으면 피드백으로 먼저 남깁니다. 이때 표본도 고친 글에 맞춰집니다.
        if body.corrected_text is not None:
            await self._leave_correction(sample_id, body.corrected_text)

        async with session_scope(self._session_factory) as session:
            sample = await SampleRepository(session).get(sample_id)
            if sample is None:
                raise _not_found()
            # 정답으로 쓸 글이 없으면 학습 묶음이나 평가 문항으로 옮기지 않습니다.
            can_keep = is_eligible(score=sample.score, has_correction=sample.has_correction)
            if body.status in _STATUSES_NEEDING_ANSWER and not can_keep:
                raise _needs_correction()

            # 사용자가 정한 것으로 남깁니다.
            is_excluded = body.status == SampleStatus.EXCLUDED
            sample.status = body.status.value
            sample.decided_by = SampleDecider.USER.value
            sample.exclusion_reason = ExclusionReason.USER.value if is_excluded else None
            await session.flush()
            await session.refresh(sample)
            views = await _views(session, [sample])
        if not views:
            raise _not_found()
        return views[0]

    async def _leave_correction(self, sample_id: uuid.UUID, corrected_text: str) -> None:
        """검토하며 적은 고친 답을 그 답의 피드백으로 남깁니다. 앞서 붙인 이유와 올바른 도구 호출은 그대로 둡니다."""
        async with session_scope(self._session_factory) as session:
            sample = await SampleRepository(session).get(sample_id)
            if sample is None:
                raise _not_found()
            message_id = sample.message_id
            latest = await FeedbackRepository(session).latest_for_message(message_id)
            tags = [ReasonTag(tag) for tag in latest.reason_tags] if latest is not None else []
            tool_call = corrected_tool_call_of(latest) if latest is not None else None
        body = FeedbackBody(
            corrected_text=corrected_text, reason_tags=tags, corrected_tool_call=tool_call
        )
        await self._feedback.leave(message_id, body, channel=RequestChannel.SCREEN, reviewing=True)
