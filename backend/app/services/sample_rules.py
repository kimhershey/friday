"""
@file sample_rules.py
@description service 계층(SVC-FB-03) — 피드백에서 학습 표본의 상태를 정하는 규칙입니다(TR-11). DB에 닿지 않는 계산만 둡니다.
@module backend.app.services.sample_rules

직접 남긴 평가가 기준 점수 이상이거나 고친 답이 있으면 바로 확정하고, 그 밖의 것은 후보로 둡니다.
사용자가 검토 화면에서 정한 상태는 피드백이 바뀌어도 지킵니다.
"""

import hashlib
from dataclasses import dataclass

from shared.domain.feedback import (
    SCORE_GOOD,
    SCORE_HIGH_FROM,
    USER_ORIGINS,
    ExclusionReason,
    FeedbackKind,
    SampleDecider,
    SampleStatus,
    ScoreOrigin,
)

_PAIR_SEPARATOR = "\0"


@dataclass(frozen=True)
class FeedbackFacts:
    """
    답에 지금 남아 있는 피드백에서 표본에 필요한 것만 뽑은 값.

    @param kind: 평가인지 고친 답인지
    @param score: 답에 매긴 점수
    @param origin: 점수를 누가 매겼는지
    @param needs_review: 밖에서 읽은 글이 든 턴인지
    """

    kind: FeedbackKind
    score: float
    origin: ScoreOrigin
    needs_review: bool


@dataclass(frozen=True)
class CurrentSample:
    """
    이미 있는 표본의 상태.

    @param status: 지금의 상태
    @param decided_by: 그 상태를 누가 정했는지
    @param exclusion_reason: 제외한 까닭
    """

    status: SampleStatus
    decided_by: SampleDecider
    exclusion_reason: ExclusionReason | None


@dataclass(frozen=True)
class SampleDecision:
    """
    규칙이 정한 표본의 모습.

    @param status: 상태
    @param decided_by: 누가 정했는지
    @param score: 표본의 점수
    @param has_correction: 고친 답이 있는지
    @param exclusion_reason: 제외한 까닭
    """

    status: SampleStatus
    decided_by: SampleDecider
    score: float
    has_correction: bool
    exclusion_reason: ExclusionReason | None


def pair_hash(query: str, output: str) -> str:
    """
    질문과 답의 쌍을 가리는 해시를 만듭니다. 같은 쌍은 한 번만 넣을 때 씁니다.

    @param query: 사용자의 말
    @param output: 표본의 답(고친 답이 있으면 고친 글)
    @returns: 16진수 64자
    """
    joined = f"{query.strip()}{_PAIR_SEPARATOR}{output.strip()}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def sample_score(facts: FeedbackFacts) -> float:
    """표본의 점수를 정합니다. 고친 답은 그 글을 정답으로 보아 1.0입니다(TR-09)."""
    if facts.kind == FeedbackKind.CORRECTION:
        return SCORE_GOOD
    return facts.score


def is_eligible(*, score: float, has_correction: bool) -> bool:
    """학습 묶음에 넣을 만한지 봅니다. 고친 답이 있거나 점수가 기준 이상이어야 합니다."""
    return has_correction or score >= SCORE_HIGH_FROM


def decide(
    facts: FeedbackFacts, *, current: CurrentSample | None, has_duplicate: bool
) -> SampleDecision:
    """
    피드백과 지금의 표본에서 표본의 새 모습을 정합니다.

    @param facts: 답에 지금 남아 있는 피드백
    @param current: 이미 있는 표본. 처음이면 None
    @param has_duplicate: 질문과 답이 같은 다른 표본이 제외되지 않은 채 있는지
    @returns: 표본의 새 모습
    """
    has_correction = facts.kind == FeedbackKind.CORRECTION
    score = sample_score(facts)
    eligible = is_eligible(score=score, has_correction=has_correction)

    # 사용자가 정한 상태는 지킵니다. 확정만은 넣을 만하지 않게 되면 후보로 돌립니다.
    if current is not None and current.decided_by == SampleDecider.USER:
        lost_ground = current.status == SampleStatus.CONFIRMED and not eligible
        if not lost_ground:
            return SampleDecision(
                status=current.status,
                decided_by=SampleDecider.USER,
                score=score,
                has_correction=has_correction,
                exclusion_reason=current.exclusion_reason,
            )

    status = _automatic_status(facts, eligible=eligible, has_duplicate=has_duplicate)
    reason = ExclusionReason.DUPLICATE if status == SampleStatus.EXCLUDED else None
    return SampleDecision(
        status=status,
        decided_by=SampleDecider.AUTO,
        score=score,
        has_correction=has_correction,
        exclusion_reason=reason,
    )


def _automatic_status(facts: FeedbackFacts, *, eligible: bool, has_duplicate: bool) -> SampleStatus:
    """사용자가 정하지 않은 표본의 상태를 규칙으로 정합니다."""
    # 밖에서 읽은 글이 든 턴은 사용자가 확인하기 전에는 확정하지 않습니다(TR-09).
    if facts.needs_review:
        return SampleStatus.CANDIDATE
    if not eligible:
        return SampleStatus.CANDIDATE
    # 같은 쌍은 하나만 넣습니다(TR-11).
    if has_duplicate:
        return SampleStatus.EXCLUDED
    # 사용자가 직접 남긴 것만 바로 확정합니다. 자동 점수는 후보로 둡니다.
    if facts.origin in USER_ORIGINS:
        return SampleStatus.CONFIRMED
    return SampleStatus.CANDIDATE
