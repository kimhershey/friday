"""
@file auto_score.py
@description 공용 낱말(CMN) — 피드백이 없는 답에 자동으로 매기는 점수의 신호와 계산입니다(TR-10).
@module shared.domain.auto_score

자동 점수는 두 가지에서 나옵니다. 하나는 턴에 남은 자동 신호(다시 물음, 끼어들어 고쳐 말함,
승인 거부, 형식 오류)이고, 다른 하나는 이 PC의 모델이 매기는 채점 모델의 점수입니다.
자동 점수만으로는 표본이 확정되지 않고, 사용자가 직접 남긴 평가가 항상 우선합니다.
DB에 닿지 않는 계산만 둡니다.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

# 설정 테이블의 키. 채점 모델을 쓸지입니다. 정한 적이 없으면 쓰지 않습니다.
JUDGE_SETTING_KEY = "feedback.auto_judge"
JUDGE_DEFAULT = False

# 자동 점수의 줄에 적는 "어디서 남겼는지". 사용자가 남긴 것이 아니라는 뜻입니다.
AUTO_CHANNEL = "auto"

# 나쁜 신호가 없는 답의 점수. 표본을 뽑는 기준 점수와 같아, 사용자가 검토 화면에서 바로 확정할 수 있습니다.
_SCORE_NO_BAD_SIGNAL = 0.7
# 시킨 일을 도구로 끝낸 답에 더하는 점수.
_BONUS_TASK_DONE = 0.1
# 나쁜 신호가 하나 있는 답의 점수와, 하나 더 있을 때마다 빼는 점수.
_SCORE_BAD_SIGNAL = 0.3
_PENALTY_EXTRA_BAD_SIGNAL = 0.1
_SCORE_FLOOR = 0.1

# 다시 물은 것으로 보는 두 말의 닮은 정도(글자 두 개씩의 묶음이 겹치는 비율).
_REASK_SIMILARITY = 0.5
# 이보다 짧은 말은 닮은 정도를 재지 않습니다. "응", "그래" 같은 말이 겹치는 것을 막습니다.
_MIN_COMPARED_CHARACTERS = 4
# 앞의 답이 틀렸다고 고쳐 말할 때 쓰는 말.
_CORRECTION_PHRASES = ("그게 아니", "그거 말고", "그것 말고", "다시 말해", "다시 알려", "틀렸")

_NOT_LETTERS = re.compile(r"[\W_]+")


class AutoSignal(StrEnum):
    """턴에서 읽은 자동 신호."""

    # 답을 듣고 같은 것을 다시 묻거나 고쳐 말함.
    REASKED = "reasked"
    # 답하는 중에 끼어들어 끊고 이어서 다른 말을 함.
    INTERRUPTED = "interrupted"
    # 프라이데이가 하려던 동작을 사용자가 거부함.
    APPROVAL_DENIED = "approval_denied"
    # 모델이 도구 호출의 형식을 틀림.
    FORMAT_ERROR = "format_error"
    # 답을 듣고 다시 묻지 않음.
    NOT_REASKED = "not_reasked"
    # 시킨 일을 도구로 끝냄.
    TASK_DONE = "task_done"
    # 채점 모델의 답을 읽지 못해 채점 모델의 점수가 없음. 점수에는 영향이 없습니다.
    JUDGE_UNREADABLE = "judge_unreadable"


BAD_SIGNALS: frozenset[AutoSignal] = frozenset(
    {
        AutoSignal.REASKED,
        AutoSignal.INTERRUPTED,
        AutoSignal.APPROVAL_DENIED,
        AutoSignal.FORMAT_ERROR,
    }
)


class AutoScoreStep(StrEnum):
    """자동 점수 작업의 단계."""

    SIGNALS = "signals"
    JUDGE = "judge"


@dataclass(frozen=True)
class TurnFacts:
    """
    턴 하나에서 자동 신호를 읽을 때 쓰는 값.

    @param question: 사용자가 한 말
    @param next_question: 답을 들은 뒤 정해 둔 시간 안에 사용자가 이어서 한 말. 없으면 None
    @param was_interrupted: 답하는 중에 사용자가 끼어들어 답이 끊겼는지
    @param approvals_denied: 사용자가 거부한 동작의 수
    @param had_format_error: 모델이 도구 호출의 형식을 틀린 적이 있는지
    @param tools_succeeded: 끝까지 한 도구 호출의 수
    @param tools_unfinished: 끝까지 하지 못한 도구 호출의 수(실패, 거부, 취소 등)
    @param completed: 턴이 한도나 오류 없이 끝났는지
    """

    question: str
    next_question: str | None = None
    was_interrupted: bool = False
    approvals_denied: int = 0
    had_format_error: bool = False
    tools_succeeded: int = 0
    tools_unfinished: int = 0
    completed: bool = True


def _letters(text: str) -> str:
    """닮은 정도를 잴 수 있게 띄어쓰기와 문장 부호를 빼고 소문자로 바꿉니다."""
    return _NOT_LETTERS.sub("", text.lower())


def _pairs(letters: str) -> set[str]:
    """글자 두 개씩의 묶음을 만듭니다."""
    return {letters[index : index + 2] for index in range(len(letters) - 1)}


def is_reask(question: str, next_question: str) -> bool:
    """
    이어서 한 말이 앞의 질문을 다시 묻거나 고쳐 말한 것인지 봅니다.

    @param question: 앞의 질문
    @param next_question: 답을 들은 뒤 이어서 한 말
    @returns: 고쳐 말하는 표현이 들었거나, 두 말의 글자 묶음이 절반 넘게 겹치면 True
    """
    # 1) 고쳐 말하는 표현이 들었는지 봅니다.
    if any(phrase in next_question for phrase in _CORRECTION_PHRASES):
        return True

    # 2) 두 말이 닮았는지 봅니다. 너무 짧은 말은 재지 않습니다.
    first = _letters(question)
    second = _letters(next_question)
    is_too_short = min(len(first), len(second)) < _MIN_COMPARED_CHARACTERS
    if is_too_short:
        return False
    first_pairs = _pairs(first)
    second_pairs = _pairs(second)
    union = first_pairs | second_pairs
    if not union:
        return False
    return len(first_pairs & second_pairs) / len(union) >= _REASK_SIMILARITY


def signals_have_bad(signals: tuple[AutoSignal, ...] | list[AutoSignal]) -> bool:
    """나쁜 신호가 하나라도 들었는지 봅니다."""
    return any(signal in BAD_SIGNALS for signal in signals)


def detect_signals(facts: TurnFacts) -> tuple[AutoSignal, ...]:
    """
    턴 하나에서 자동 신호를 읽습니다.

    @param facts: 턴에서 읽은 값
    @returns: 신호의 목록. 나쁜 신호가 먼저 옵니다.
    """
    signals: list[AutoSignal] = []
    has_follow_up = facts.next_question is not None

    # 1) 나쁜 신호
    was_cut_and_followed = facts.was_interrupted and has_follow_up
    if was_cut_and_followed:
        signals.append(AutoSignal.INTERRUPTED)
    was_reasked = facts.next_question is not None and is_reask(facts.question, facts.next_question)
    if was_reasked:
        signals.append(AutoSignal.REASKED)
    if facts.approvals_denied > 0:
        signals.append(AutoSignal.APPROVAL_DENIED)
    if facts.had_format_error:
        signals.append(AutoSignal.FORMAT_ERROR)

    # 2) 좋은 신호
    if not was_reasked and not was_cut_and_followed:
        signals.append(AutoSignal.NOT_REASKED)
    did_all_tools = facts.tools_succeeded > 0 and facts.tools_unfinished == 0
    if facts.completed and did_all_tools and not signals_have_bad(signals):
        signals.append(AutoSignal.TASK_DONE)
    return tuple(signals)


def signal_score(signals: tuple[AutoSignal, ...]) -> float:
    """
    자동 신호만으로 점수를 매깁니다.

    @param signals: 턴에서 읽은 신호
    @returns: 0에서 1 사이의 점수. 나쁜 신호가 있으면 표본을 뽑는 기준 점수보다 낮습니다.
    """
    bad_count = sum(1 for signal in signals if signal in BAD_SIGNALS)
    if bad_count > 0:
        score = _SCORE_BAD_SIGNAL - _PENALTY_EXTRA_BAD_SIGNAL * (bad_count - 1)
        return round(max(score, _SCORE_FLOOR), 2)

    score = _SCORE_NO_BAD_SIGNAL
    if AutoSignal.TASK_DONE in signals:
        score += _BONUS_TASK_DONE
    return round(score, 2)


def combined_score(signals: tuple[AutoSignal, ...], judge_score: float) -> float:
    """
    채점 모델의 점수에 자동 신호를 반영합니다. 두 점수의 평균입니다.

    나쁜 신호가 있는 답은 채점 모델이 만점을 줘도 표본을 뽑는 기준 점수에 닿지 않습니다.

    @param signals: 턴에서 읽은 신호
    @param judge_score: 채점 모델의 점수(0에서 1)
    """
    return round((signal_score(signals) + judge_score) / 2, 2)
