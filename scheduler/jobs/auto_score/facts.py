"""
@file facts.py
@description 자동 점수(SCH-JOBS) — 답 하나의 턴에 남은 기록을 자동 신호의 규칙이 읽는 값으로 바꿉니다(TR-10). DB에 닿지 않습니다.
@module scheduler.jobs.auto_score.facts
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from harness.loop.trace import StopReason, TurnOutcome
from shared.db.repositories.auto_score_read_repository import FollowUp, ToolStep, TurnRunFacts
from shared.domain.auto_score import TurnFacts
from shared.domain.tools import ExecutionOutcome


def was_interrupted(content: dict[str, Any]) -> bool:
    """
    답의 메시지가 사용자가 끼어들어 끊긴 답인지 봅니다.

    @param content: 메시지의 표준 모양(JSON)
    """
    meta = content.get("meta")
    if not isinstance(meta, dict):
        return False
    return meta.get("was_interrupted") is True


def _had_format_error(run: TurnRunFacts | None, steps: Sequence[ToolStep]) -> bool:
    """모델이 도구 호출의 형식을 틀린 적이 있는지 봅니다."""
    # 1) 인자의 형식이 틀려 하지 못한 도구 호출
    if any(step.outcome == ExecutionOutcome.INVALID.value for step in steps):
        return True
    if run is None:
        return False

    # 2) 형식 오류로 턴이 멈춤
    if run.stop_reason == StopReason.TOOL_FORMAT.value:
        return True

    # 3) 버리고 다시 부른 모델 호출 가운데, 다른 나라 글자 때문이 아닌 것은 형식 오류입니다.
    model_calls = run.trace.get("model_calls")
    discarded = 0
    if isinstance(model_calls, list):
        discarded = sum(
            1 for call in model_calls if isinstance(call, dict) and call.get("discarded") is True
        )
    language_retries = run.trace.get("language_retries")
    if not isinstance(language_retries, int):
        language_retries = 0
    return discarded > language_retries


def build_turn_facts(
    *,
    question: str,
    answered_at: datetime,
    answer_content: dict[str, Any],
    follow_up: FollowUp | None,
    run: TurnRunFacts | None,
    steps: Sequence[ToolStep],
    reask_seconds: float,
) -> TurnFacts:
    """
    답 하나의 턴에 남은 기록을 자동 신호의 규칙이 읽는 값으로 바꿉니다.

    @param question: 사용자가 한 말
    @param answered_at: 답한 시각
    @param answer_content: 답의 메시지(표준 모양)
    @param follow_up: 다음 턴에 사용자가 한 첫 말. 없으면 None
    @param run: 턴의 실행 기록. 없으면 None
    @param steps: 턴에서 한 도구 호출
    @param reask_seconds: 답 뒤 이 시간 안에 이어서 한 말만 봅니다.
    """
    # 답을 듣고 한참 뒤에 한 말은 그 답 때문에 한 말로 보지 않습니다.
    next_question: str | None = None
    if follow_up is not None:
        waited_seconds = (follow_up.said_at - answered_at).total_seconds()
        if waited_seconds <= reask_seconds:
            next_question = follow_up.text

    succeeded = sum(1 for step in steps if step.outcome == ExecutionOutcome.SUCCEEDED.value)
    denied = sum(1 for step in steps if step.outcome == ExecutionOutcome.DENIED.value)
    return TurnFacts(
        question=question,
        next_question=next_question,
        was_interrupted=was_interrupted(answer_content),
        approvals_denied=denied,
        had_format_error=_had_format_error(run, steps),
        tools_succeeded=succeeded,
        tools_unfinished=len(steps) - succeeded,
        completed=run is None or run.outcome == TurnOutcome.COMPLETED.value,
    )
