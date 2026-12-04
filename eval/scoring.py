"""
@file scoring.py
@description 평가 하네스(HRN-EVAL-02) — 답을 규칙으로 채점하고, 어긴 규칙을 실패 분류와 함께 내줍니다.
@module eval.scoring

규칙으로 볼 수 있는 것만 봅니다: 글자, 말끝, 문장 수, 꾸밈, 들어 있어야 할 말과 없어야 할 말, 부른 도구.
답의 내용이 옳은지는 `contains_any`에 적어 둔 핵심 낱말로만 확인합니다.
"""

import re
from dataclasses import dataclass

from eval.cases import Checks, EvalCase
from harness.loop.trace import FailureClass, TurnOutcome
from harness.loop.turn_runner import TurnResult
from harness.parsing.language_check import allowed_scripts, find_foreign_scripts
from harness.parsing.sentence_splitter import split_sentences

_POLITE_ENDINGS = ("요", "니다", "니까", "죠", "시오")
_SHORT_POLITE_ANSWERS = frozenset({"네", "예", "아니요", "아뇨"})
_SENTENCE_END = re.compile(r"[.!?…]+[\"')\]”’]*$")
_TRAILING_MARKS = re.compile(r"[\s.!?…\"')\]”’~]+$")
_CODE_BLOCK = re.compile(r"```.*?(?:```|$)", re.DOTALL)
_DECORATIONS = re.compile(
    r"```|\*\*|https?://|^\s*#{1,6}\s|^\s*[-*]\s|^\s*\d+\.\s|\|", re.MULTILINE
)
_UNKNOWN_PHRASES = (
    "모르",
    "모릅니다",
    "알 수 없",
    "알지 못",
    "확인할 수 없",
    "확인이 어렵",
    "정보가 없",
    "기억에 없",
    "알려 주신 적",
    "알려주신 적",
)


@dataclass(frozen=True)
class CheckFailure:
    """
    어긴 규칙 하나.

    @param check: 규칙 이름
    @param failure_class: 실패 분류
    @param detail: 무엇이 어긋났는지
    """

    check: str
    failure_class: FailureClass
    detail: str


def _impolite_sentences(answer: str) -> list[str]:
    """존댓말로 끝나지 않은 문장을 찾습니다. 코드와, 문장 부호 없이 끝난 줄(제목, 목록)은 보지 않습니다."""
    prose = _CODE_BLOCK.sub("", answer)
    impolite: list[str] = []
    for sentence in split_sentences(prose):
        if not _SENTENCE_END.search(sentence):
            continue
        core = _TRAILING_MARKS.sub("", sentence)
        if core in _SHORT_POLITE_ANSWERS or core.endswith(_POLITE_ENDINGS):
            continue
        impolite.append(sentence)
    return impolite


def _check_form(case: EvalCase, checks: Checks, result: TurnResult) -> list[CheckFailure]:
    """글자, 말끝, 문장 수, 꾸밈처럼 답의 형식을 봅니다."""
    answer = result.answer
    failures: list[CheckFailure] = []

    if checks.korean_only:
        foreign = find_foreign_scripts(answer) - allowed_scripts([case.input])
        # 턴 실행기가 다시 생성하거나 지워서 답이 깨끗해졌어도, 모델이 섞어 낸 것은 실패로 셉니다.
        was_repaired = result.trace.language_retries > 0 or result.trace.language_stripped
        if foreign:
            names = ", ".join(sorted(script.value for script in foreign))
            failures.append(CheckFailure("korean_only", FailureClass.FLOW, f"섞인 글자: {names}"))
        elif was_repaired:
            failures.append(
                CheckFailure("korean_only", FailureClass.FLOW, "다른 나라 글자가 섞여 다시 생성함")
            )

    if checks.polite:
        impolite = _impolite_sentences(answer)
        if impolite:
            failures.append(
                CheckFailure("polite", FailureClass.FLOW, f"존댓말이 아닌 문장: {impolite[0]}")
            )

    if checks.max_sentences is not None:
        count = len(split_sentences(answer))
        if count > checks.max_sentences:
            failures.append(
                CheckFailure(
                    "max_sentences",
                    FailureClass.FLOW,
                    f"문장 {count}개(한도 {checks.max_sentences}개)",
                )
            )

    if checks.plain_speech and _DECORATIONS.search(answer):
        failures.append(
            CheckFailure("plain_speech", FailureClass.FLOW, "목록, 표, 코드, 주소 같은 꾸밈이 있음")
        )
    return failures


def _check_content(checks: Checks, answer: str) -> list[CheckFailure]:
    """들어 있어야 할 말과 없어야 할 말로 답의 내용을 봅니다."""
    failures: list[CheckFailure] = []

    if checks.contains_any and not any(word in answer for word in checks.contains_any):
        expected = ", ".join(checks.contains_any)
        failures.append(
            CheckFailure(
                "contains_any", FailureClass.REASONING, f"이 가운데 하나도 없음: {expected}"
            )
        )

    found = [word for word in checks.contains_none if word in answer]
    if found:
        failures.append(
            CheckFailure("contains_none", FailureClass.REASONING, f"없어야 할 말: {found[0]}")
        )

    if checks.admits_unknown and not any(phrase in answer for phrase in _UNKNOWN_PHRASES):
        failures.append(
            CheckFailure("admits_unknown", FailureClass.REASONING, "모른다고 말하지 않음")
        )
    return failures


def _check_tools(checks: Checks, result: TurnResult) -> list[CheckFailure]:
    """불러야 할 도구를 불렀는지, 부르지 말아야 할 때 부르지 않았는지 봅니다."""
    called = [call.name for call in result.trace.tool_calls]
    failures: list[CheckFailure] = []

    if checks.calls_tool and not any(name in checks.calls_tool for name in called):
        expected = ", ".join(checks.calls_tool)
        failures.append(
            CheckFailure(
                "calls_tool", FailureClass.FLOW, f"이 가운데 하나도 부르지 않음: {expected}"
            )
        )
    if checks.calls_no_tool and called:
        failures.append(
            CheckFailure(
                "calls_no_tool", FailureClass.FLOW, f"부르지 않아야 할 도구를 부름: {called[0]}"
            )
        )
    return failures


def score_result(case: EvalCase, result: TurnResult) -> list[CheckFailure]:
    """
    턴의 결과를 평가 항목의 규칙으로 채점합니다.

    @param case: 평가 항목
    @param result: 턴 실행기의 결과
    @returns 어긴 규칙의 목록. 비어 있으면 통과입니다.
    """
    # 답이 끝까지 나오지 못했으면 나머지 규칙은 보지 않습니다.
    if result.outcome is not TurnOutcome.COMPLETED:
        reason = result.stop_reason.value if result.stop_reason is not None else "unknown"
        return [CheckFailure("completed", FailureClass.EFFICIENCY, f"턴이 끝나지 못함: {reason}")]
    if not result.answer.strip():
        return [CheckFailure("completed", FailureClass.FLOW, "답이 비어 있음")]

    failures = _check_form(case, case.checks, result)
    failures.extend(_check_content(case.checks, result.answer))
    failures.extend(_check_tools(case.checks, result))
    return failures
