"""
@file test_auto_score_facts.py
@description 턴에 남은 기록을 자동 신호의 규칙이 읽는 값으로 바꾸는 일을 확인합니다(TR-10).
@module scheduler.tests.test_auto_score_facts
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from scheduler.jobs.auto_score.facts import build_turn_facts, was_interrupted
from shared.db.repositories.auto_score_read_repository import FollowUp, ToolStep, TurnRunFacts
from shared.domain.auto_score import TurnFacts

_ANSWERED_AT = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)


def _run(
    *, outcome: str = "completed", stop_reason: str | None = None, **trace: Any
) -> TurnRunFacts:
    return TurnRunFacts(turn_id="t1", outcome=outcome, stop_reason=stop_reason, trace=trace)


def _facts(
    *,
    follow_up: FollowUp | None = None,
    run: TurnRunFacts | None = None,
    steps: tuple[ToolStep, ...] = (),
    content: dict[str, Any] | None = None,
) -> TurnFacts:
    return build_turn_facts(
        question="질문",
        answered_at=_ANSWERED_AT,
        answer_content=content if content is not None else {},
        follow_up=follow_up,
        run=run,
        steps=steps,
        reask_seconds=300,
    )


def test_a_turn_without_records_reads_as_a_plain_finished_turn() -> None:
    assert _facts() == TurnFacts(question="질문")


def test_only_follow_ups_inside_the_window_are_kept() -> None:
    soon = FollowUp(text="다시", said_at=_ANSWERED_AT + timedelta(seconds=300))
    late = FollowUp(text="다시", said_at=_ANSWERED_AT + timedelta(seconds=301))

    assert _facts(follow_up=soon).next_question == "다시"
    assert _facts(follow_up=late).next_question is None


def test_the_cut_mark_is_read_from_the_message() -> None:
    assert was_interrupted({"meta": {"was_interrupted": True}}) is True
    assert was_interrupted({"meta": {"was_interrupted": False}}) is False
    assert was_interrupted({"meta": None}) is False
    assert was_interrupted({}) is False


def test_tool_outcomes_are_counted() -> None:
    steps = (
        ToolStep(title="앱 열기", outcome="succeeded", result_summary=None),
        ToolStep(title="파일 지우기", outcome="denied", result_summary=None),
        ToolStep(title="창 찾기", outcome="failed", result_summary=None),
    )

    facts = _facts(steps=steps)

    assert (facts.tools_succeeded, facts.tools_unfinished, facts.approvals_denied) == (1, 2, 1)
    assert facts.had_format_error is False


def test_format_errors_are_read_from_three_places() -> None:
    invalid_call = (ToolStep(title="볼륨 바꾸기", outcome="invalid", result_summary=None),)
    stopped = _run(outcome="failed", stop_reason="tool_format")
    retried = _run(model_calls=[{"discarded": True}, {"discarded": False}], language_retries=0)
    foreign = _run(model_calls=[{"discarded": True}, {"discarded": False}], language_retries=1)

    assert _facts(steps=invalid_call).had_format_error is True
    assert _facts(run=stopped).had_format_error is True
    assert _facts(run=retried).had_format_error is True
    # 다른 나라 글자 때문에 다시 부른 것은 형식 오류가 아닙니다.
    assert _facts(run=foreign).had_format_error is False


def test_a_turn_that_did_not_complete_is_marked() -> None:
    assert _facts(run=_run(outcome="limit_reached")).completed is False
    assert _facts(run=_run()).completed is True
