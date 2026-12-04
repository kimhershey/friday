"""
@file sample_sync.py
@description 피드백과 표본(CMN-FB-02) — 답 하나의 피드백이나 자동 점수가 바뀔 때 그 답의 학습 표본을 맞춥니다(TR-10, TR-11).
@module shared.feedback.sample_sync

피드백을 남기거나 거두는 것과 같은 트랜잭션 안에서 불려, 피드백과 표본이 어긋나지 않게 합니다.
표본에는 글을 담지 않고 답과 피드백을 가리키기만 합니다. 표본을 정하는 줄은 사용자가 남긴 것이
있으면 그것이고, 없으면 가장 나중의 자동 점수입니다.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.repositories.export_read_repository import ExportReadRepository
from shared.db.repositories.feedback_repository import FeedbackRepository, deciding_feedback
from shared.db.repositories.sample_repository import SampleRepository
from shared.db.tables.conversations import MessageRow
from shared.db.tables.feedback import FeedbackEventRow, TrainingSampleRow
from shared.domain.feedback import (
    SCORE_BAD,
    ExclusionReason,
    FeedbackKind,
    SampleDecider,
    SampleStatus,
    ScoreOrigin,
    pair_hash,
)
from shared.feedback.sample_rules import (
    CurrentSample,
    FeedbackFacts,
    SampleDecision,
    decide,
)


def facts_of(feedback: FeedbackEventRow) -> FeedbackFacts:
    """피드백 한 줄에서 표본의 규칙에 필요한 값만 뽑습니다."""
    return FeedbackFacts(
        kind=FeedbackKind(feedback.kind),
        score=feedback.score if feedback.score is not None else SCORE_BAD,
        origin=ScoreOrigin(feedback.origin),
        needs_review=feedback.needs_review,
    )


def current_of(sample: TrainingSampleRow) -> CurrentSample:
    """표본의 줄에서 지금의 상태를 뽑습니다."""
    reason = sample.exclusion_reason
    return CurrentSample(
        status=SampleStatus(sample.status),
        decided_by=SampleDecider(sample.decided_by),
        exclusion_reason=ExclusionReason(reason) if reason is not None else None,
    )


def sample_output(answer: MessageRow, feedback: FeedbackEventRow) -> str:
    """표본의 답을 고릅니다. 고친 답이 있으면 고친 글, 없으면 원래의 답입니다."""
    if feedback.kind == FeedbackKind.CORRECTION.value and feedback.corrected_text is not None:
        return feedback.corrected_text
    return answer.plain_text


def _apply(sample: TrainingSampleRow, decision: SampleDecision, *, needs_review: bool) -> None:
    """규칙이 정한 모습을 표본의 줄에 옮깁니다."""
    reason = decision.exclusion_reason
    sample.status = decision.status.value
    sample.decided_by = decision.decided_by.value
    sample.score = decision.score
    sample.has_correction = decision.has_correction
    sample.needs_review = needs_review
    sample.exclusion_reason = reason.value if reason is not None else None


class SampleSynchronizer:
    """답 하나의 표본을 그 답에 지금 남아 있는 피드백이나 자동 점수에 맞추는 일."""

    async def sync(self, session: AsyncSession, answer: MessageRow) -> None:
        """
        답 하나의 표본을 만들거나, 고치거나, 지웁니다.

        @param session: 피드백을 바꾼 것과 같은 DB 세션
        @param answer: 답(assistant 메시지)
        """
        samples = SampleRepository(session)
        repository = FeedbackRepository(session)
        feedback = deciding_feedback(
            await repository.latest_for_message(answer.id),
            await repository.latest_auto_for_message(answer.id),
        )

        # 평가를 거뒀고 자동 점수도 없으면 표본도 없앱니다.
        if feedback is None:
            await samples.delete_by_message(answer.id)
            return

        # 질문과 답의 쌍으로 같은 표본이 이미 있는지 봅니다.
        turn = (answer.conversation_id, answer.turn_index)
        questions = await ExportReadRepository(session).turn_questions([turn])
        digest = pair_hash(questions.get(turn, ""), sample_output(answer, feedback))
        has_duplicate = await samples.has_other_with_hash(digest, message_id=answer.id)

        # 규칙으로 상태를 정해 줄에 옮깁니다.
        existing = await samples.get_by_message(answer.id)
        current = current_of(existing) if existing is not None else None
        decision = decide(facts_of(feedback), current=current, has_duplicate=has_duplicate)
        sample = existing
        if sample is None:
            sample = TrainingSampleRow(
                conversation_id=answer.conversation_id,
                turn_index=answer.turn_index,
                message_id=answer.id,
            )
        sample.pair_hash = digest
        _apply(sample, decision, needs_review=feedback.needs_review)
        if existing is None:
            await samples.add(sample)
            return
        await session.flush()
