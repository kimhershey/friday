"""
@file test_evals.py
@description 모델 교체의 판정(TR-04)이 전체 점수, 세트별 하락, 속도의 기준을 지키는지 확인합니다.
@module shared.tests.test_evals
"""

from typing import Any

from shared.domain.evals import (
    ReplaceBlocker,
    SetScore,
    judge_replacement,
    overall_score,
    parse_set_scores,
)


def _scores(chat: int, tools: int, *, chat_version: int = 1) -> tuple[SetScore, ...]:
    """대화 세트 100개와 도구 호출 세트 100개의 점수를 만듭니다."""
    return (
        SetScore(set_id="chat", set_version=chat_version, total=100, passed=chat),
        SetScore(set_id="tools", set_version=1, total=100, passed=tools),
    )


def test_overall_score_pools_the_cases_of_every_set() -> None:
    scores = (
        SetScore(set_id="chat", set_version=1, total=30, passed=30),
        SetScore(set_id="tools", set_version=1, total=10, passed=0),
    )

    assert overall_score(scores) == 0.75
    assert overall_score(()) == 0.0


def test_replacement_is_recommended_when_every_rule_holds() -> None:
    verdict = judge_replacement(_scores(70, 72), _scores(76, 71), tokens_per_second=23.0)

    assert verdict.recommended
    assert (verdict.before, verdict.after) == (0.71, 0.735)
    assert verdict.worst_set is not None
    assert verdict.worst_set.set_id == "tools"
    assert round(verdict.worst_set.delta, 4) == -0.01


def test_gain_of_exactly_two_points_is_enough() -> None:
    verdict = judge_replacement(_scores(71, 71), _scores(73, 73), tokens_per_second=None)

    assert verdict.recommended
    assert round(verdict.gain, 4) == 0.02


def test_small_gain_is_not_recommended() -> None:
    verdict = judge_replacement(_scores(70, 70), _scores(72, 71), tokens_per_second=None)

    assert verdict.blockers == (ReplaceBlocker.GAIN_TOO_SMALL,)


def test_a_set_that_drops_over_one_point_blocks_the_replacement() -> None:
    # 대화는 크게 올랐지만 도구 호출이 2%p 내렸습니다.
    verdict = judge_replacement(_scores(70, 70), _scores(80, 68), tokens_per_second=None)

    assert verdict.blockers == (ReplaceBlocker.SET_DROPPED,)
    assert verdict.worst_set is not None and verdict.worst_set.set_id == "tools"


def test_slow_model_is_not_recommended_but_unmeasured_speed_is_skipped() -> None:
    slow = judge_replacement(_scores(70, 70), _scores(80, 80), tokens_per_second=12.5)
    unmeasured = judge_replacement(_scores(70, 70), _scores(80, 80), tokens_per_second=None)

    assert slow.blockers == (ReplaceBlocker.TOO_SLOW,)
    assert unmeasured.recommended


def test_runs_over_different_sets_are_not_compared() -> None:
    other_version = judge_replacement(
        _scores(70, 70), _scores(90, 90, chat_version=2), tokens_per_second=None
    )
    missing_set = judge_replacement(_scores(70, 70), _scores(90, 90)[:1], tokens_per_second=None)
    no_baseline = judge_replacement((), _scores(90, 90), tokens_per_second=None)

    assert other_version.blockers == (ReplaceBlocker.SETS_DIFFER,)
    assert missing_set.blockers == (ReplaceBlocker.SETS_DIFFER,)
    assert no_baseline.blockers == (ReplaceBlocker.SETS_DIFFER,)
    assert no_baseline.worst_set is None


def test_set_records_are_parsed_and_broken_rows_skipped() -> None:
    records: list[dict[str, Any]] = [
        {"set_id": "chat", "set_version": 2, "total": 12, "passed": 9, "score": 0.75},
        {"set_id": "tools", "set_version": "1", "total": 8, "passed": 8},
        {"total": 3},
    ]

    assert parse_set_scores(records) == (
        SetScore(set_id="chat", set_version=2, total=12, passed=9),
    )
