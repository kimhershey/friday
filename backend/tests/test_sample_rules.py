"""
@file test_sample_rules.py
@description 피드백에서 학습 표본의 상태를 정하는 규칙을 확인합니다(TR-11).
@module backend.tests.test_sample_rules
"""

import pytest

from backend.app.services.sample_rules import (
    CurrentSample,
    FeedbackFacts,
    decide,
    is_eligible,
)
from shared.domain.feedback import (
    ExclusionReason,
    FeedbackKind,
    SampleDecider,
    SampleStatus,
    ScoreOrigin,
    pair_hash,
)


def _rating(
    score: float,
    *,
    origin: ScoreOrigin = ScoreOrigin.USER_RATING,
    needs_review: bool = False,
) -> FeedbackFacts:
    return FeedbackFacts(
        kind=FeedbackKind.RATING, score=score, origin=origin, needs_review=needs_review
    )


def _correction(*, needs_review: bool = False) -> FeedbackFacts:
    return FeedbackFacts(
        kind=FeedbackKind.CORRECTION,
        score=0.0,
        origin=ScoreOrigin.USER_RATING,
        needs_review=needs_review,
    )


def _user(status: SampleStatus, reason: ExclusionReason | None = None) -> CurrentSample:
    return CurrentSample(status=status, decided_by=SampleDecider.USER, exclusion_reason=reason)


def test_the_same_pair_gets_the_same_hash_whatever_the_outer_spaces() -> None:
    assert pair_hash("질문", "답") == pair_hash(" 질문\n", "답 ")
    assert pair_hash("질문", "답") != pair_hash("질문답", "")
    assert len(pair_hash("질문", "답")) == 64


@pytest.mark.parametrize(
    ("score", "has_correction", "expected"),
    [(0.7, False, True), (0.69, False, False), (0.0, True, True), (1.0, False, True)],
)
def test_a_sample_is_eligible_from_the_threshold_or_with_a_correction(
    score: float, has_correction: bool, expected: bool
) -> None:
    assert is_eligible(score=score, has_correction=has_correction) is expected


def test_a_high_rating_left_by_the_user_is_confirmed_at_once() -> None:
    decision = decide(_rating(1.0), current=None, has_duplicate=False)

    assert (decision.status, decision.decided_by) == (SampleStatus.CONFIRMED, SampleDecider.AUTO)
    assert (decision.score, decision.has_correction) == (1.0, False)


def test_a_low_rating_stays_a_candidate() -> None:
    decision = decide(_rating(0.0), current=None, has_duplicate=False)

    assert decision.status == SampleStatus.CANDIDATE


def test_a_corrected_answer_is_confirmed_with_full_score() -> None:
    decision = decide(_correction(), current=None, has_duplicate=False)

    assert (decision.status, decision.score, decision.has_correction) == (
        SampleStatus.CONFIRMED,
        1.0,
        True,
    )


@pytest.mark.parametrize("origin", [ScoreOrigin.AUTO_SIGNAL, ScoreOrigin.JUDGE])
def test_an_automatic_score_never_confirms_by_itself(origin: ScoreOrigin) -> None:
    decision = decide(_rating(0.95, origin=origin), current=None, has_duplicate=False)

    assert decision.status == SampleStatus.CANDIDATE


def test_a_turn_that_read_outside_text_waits_for_the_user() -> None:
    rated = decide(_rating(1.0, needs_review=True), current=None, has_duplicate=False)
    corrected = decide(_correction(needs_review=True), current=None, has_duplicate=False)

    assert rated.status == SampleStatus.CANDIDATE
    assert corrected.status == SampleStatus.CANDIDATE


def test_a_second_sample_of_the_same_pair_is_left_out() -> None:
    decision = decide(_rating(1.0), current=None, has_duplicate=True)

    assert (decision.status, decision.exclusion_reason) == (
        SampleStatus.EXCLUDED,
        ExclusionReason.DUPLICATE,
    )


def test_a_low_rating_of_the_same_pair_is_still_a_candidate() -> None:
    decision = decide(_rating(0.0), current=None, has_duplicate=True)

    assert (decision.status, decision.exclusion_reason) == (SampleStatus.CANDIDATE, None)


@pytest.mark.parametrize(
    "current",
    [
        _user(SampleStatus.EXCLUDED, ExclusionReason.USER),
        _user(SampleStatus.EVAL),
        _user(SampleStatus.CANDIDATE),
    ],
)
def test_what_the_user_decided_is_kept_when_the_feedback_changes(current: CurrentSample) -> None:
    decision = decide(_rating(1.0), current=current, has_duplicate=False)

    assert (decision.status, decision.decided_by) == (current.status, SampleDecider.USER)
    assert decision.exclusion_reason == current.exclusion_reason


def test_a_confirmed_sample_falls_back_when_its_rating_turns_bad() -> None:
    current = _user(SampleStatus.CONFIRMED)

    kept = decide(_rating(0.9), current=current, has_duplicate=True)
    dropped = decide(_rating(0.0), current=current, has_duplicate=False)

    assert (kept.status, kept.decided_by) == (SampleStatus.CONFIRMED, SampleDecider.USER)
    assert (dropped.status, dropped.decided_by) == (SampleStatus.CANDIDATE, SampleDecider.AUTO)


def test_an_automatic_state_is_decided_again_on_every_change() -> None:
    current = CurrentSample(
        status=SampleStatus.CONFIRMED, decided_by=SampleDecider.AUTO, exclusion_reason=None
    )

    decision = decide(_rating(0.0), current=current, has_duplicate=False)

    assert decision.status == SampleStatus.CANDIDATE
