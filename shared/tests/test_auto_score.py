"""
@file test_auto_score.py
@description 턴에서 자동 신호를 읽고 점수를 매기는 규칙을 확인합니다(TR-10).
@module shared.tests.test_auto_score
"""

import pytest

from shared.domain.auto_score import (
    AutoSignal,
    TurnFacts,
    combined_score,
    detect_signals,
    is_reask,
    signal_score,
)
from shared.domain.feedback import SCORE_HIGH_FROM


@pytest.mark.parametrize(
    ("question", "next_question"),
    [
        ("오늘 서울 날씨 알려 줘", "서울 날씨 알려 줘"),
        ("회의록 요약해 줘", "회의록을 요약해 줘."),
        ("내일 일정 알려 줘", "그게 아니라 모레 일정"),
        ("메모장 열어 줘", "틀렸어, 계산기야"),
    ],
)
def test_similar_or_correcting_follow_ups_count_as_reasking(
    question: str, next_question: str
) -> None:
    assert is_reask(question, next_question) is True


@pytest.mark.parametrize(
    ("question", "next_question"),
    [
        ("오늘 서울 날씨 알려 줘", "내일 아침 일곱 시에 깨워 줘"),
        # 아주 짧은 말은 겹쳐도 다시 물은 것으로 보지 않습니다.
        ("응", "응"),
        ("그래", "그래"),
        ("", ""),
    ],
)
def test_unrelated_or_tiny_follow_ups_do_not_count(question: str, next_question: str) -> None:
    assert is_reask(question, next_question) is False


def test_a_quiet_plain_answer_is_marked_as_not_reasked() -> None:
    signals = detect_signals(TurnFacts(question="수도가 어디야"))

    assert signals == (AutoSignal.NOT_REASKED,)
    # 나쁜 신호가 없으면 사용자가 검토 화면에서 바로 확정할 수 있는 점수입니다.
    assert signal_score(signals) == SCORE_HIGH_FROM


def test_an_unrelated_follow_up_is_not_a_bad_signal() -> None:
    facts = TurnFacts(question="수도가 어디야", next_question="내일 아침 일곱 시에 깨워 줘")

    assert detect_signals(facts) == (AutoSignal.NOT_REASKED,)


def test_a_finished_task_scores_higher() -> None:
    signals = detect_signals(TurnFacts(question="메모장 열어 줘", tools_succeeded=2))

    assert signals == (AutoSignal.NOT_REASKED, AutoSignal.TASK_DONE)
    assert signal_score(signals) == 0.8


@pytest.mark.parametrize(
    "facts",
    [
        # 도구 가운데 하나라도 끝까지 하지 못함
        TurnFacts(question="파일 지워 줘", tools_succeeded=1, tools_unfinished=1),
        # 턴이 한도나 오류로 끝남
        TurnFacts(question="파일 지워 줘", tools_succeeded=1, completed=False),
        # 도구를 쓰지 않음
        TurnFacts(question="안녕"),
    ],
)
def test_task_done_needs_every_tool_to_finish(facts: TurnFacts) -> None:
    assert AutoSignal.TASK_DONE not in detect_signals(facts)


def test_reasking_is_a_bad_signal() -> None:
    facts = TurnFacts(question="서울 날씨 알려 줘", next_question="서울 날씨 알려 달라고")

    signals = detect_signals(facts)

    assert signals == (AutoSignal.REASKED,)
    assert signal_score(signals) == 0.3


def test_cutting_in_and_speaking_again_is_a_bad_signal() -> None:
    facts = TurnFacts(
        question="회의록 요약해 줘", next_question="짧게 세 줄로만", was_interrupted=True
    )

    assert detect_signals(facts) == (AutoSignal.INTERRUPTED,)


def test_cutting_in_without_speaking_again_is_only_a_stop() -> None:
    facts = TurnFacts(question="회의록 요약해 줘", was_interrupted=True)

    assert detect_signals(facts) == (AutoSignal.NOT_REASKED,)


def test_denied_actions_and_format_errors_are_bad_signals() -> None:
    facts = TurnFacts(
        question="다운로드 폴더 비워 줘",
        approvals_denied=1,
        had_format_error=True,
        tools_succeeded=1,
        tools_unfinished=1,
    )

    signals = detect_signals(facts)

    assert signals == (
        AutoSignal.APPROVAL_DENIED,
        AutoSignal.FORMAT_ERROR,
        AutoSignal.NOT_REASKED,
    )
    # 나쁜 신호가 겹치면 더 낮아집니다.
    assert signal_score(signals) == 0.2


def test_the_score_never_falls_below_the_floor() -> None:
    signals = (
        AutoSignal.INTERRUPTED,
        AutoSignal.REASKED,
        AutoSignal.APPROVAL_DENIED,
        AutoSignal.FORMAT_ERROR,
    )

    assert signal_score(signals) == 0.1


def test_the_unreadable_mark_does_not_change_the_score() -> None:
    plain = (AutoSignal.NOT_REASKED,)
    marked = (AutoSignal.NOT_REASKED, AutoSignal.JUDGE_UNREADABLE)

    assert signal_score(marked) == signal_score(plain)


def test_the_judge_score_is_averaged_with_the_signals() -> None:
    good = (AutoSignal.NOT_REASKED, AutoSignal.TASK_DONE)
    bad = (AutoSignal.REASKED,)

    assert combined_score(good, 0.92) == 0.86
    # 나쁜 신호가 있으면 채점 모델이 만점을 줘도 기준 점수에 닿지 않습니다.
    assert combined_score(bad, 1.0) < SCORE_HIGH_FROM
