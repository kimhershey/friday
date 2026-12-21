"""
@file test_expression_calculator.py
@description 수식 셈(SVC-BLT)과 계산 도구(calculate)를 확인합니다. 허락하지 않은 식은 실행하지 않습니다.
@module backend.tests.test_expression_calculator
"""

from datetime import UTC, datetime

import pytest

from backend.app.services.expression_calculator import (
    MAX_EXPRESSION_CHARACTERS,
    CalculationError,
    calculate,
)
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.math_tools import CalculateTool
from shared.domain.tools import PermissionGrade, RequestChannel


def _context() -> ToolContext:
    return ToolContext(
        turn_id="t",
        conversation_id=None,
        channel=RequestChannel.SCREEN,
        now=datetime(2026, 12, 21, 3, 0, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("expression", "value"),
    [
        ("1250000 * 0.033 / 12", "3437.5"),
        ("2 ** 10", "1024"),
        ("(3 + 4) * -2", "-14"),
        ("17 // 5", "3"),
        ("17 % 5", "2"),
        ("-7 % 3", "2"),
        ("12345678901234567890 * 2", "24691357802469135780"),
        ("sqrt(144)", "12"),
        ("round(3.14159, 2)", "3.14"),
        ("round(2.5)", "3"),
        ("max(3, 7, 5) - min(3, 7, 5)", "4"),
        ("floor(-1.5) + ceil(1.2)", "0"),
        ("log10(1000)", "3"),
        ("log(8, 2)", "3"),
        ("abs(-3.50)", "3.5"),
    ],
)
def test_arithmetic_is_calculated(expression: str, value: str) -> None:
    assert calculate(expression) == value


def test_decimal_fractions_do_not_pick_up_binary_noise() -> None:
    assert calculate("0.1 + 0.2") == "0.3"
    assert calculate("sqrt(2) ** 2") == "2"
    assert calculate("sin(pi)") == "0"
    assert calculate("1 / 3") == "0.333333333333333"


def test_signs_a_model_commonly_writes_are_understood() -> None:
    assert calculate("3 × 4 ÷ 2") == "6"
    assert calculate("2^8") == "256"
    # 수 뒤에 홀로 붙은 %는 백분율, 두 수 사이의 %는 나머지입니다.
    assert calculate("200 * 15%") == "30"
    assert calculate("100 * 5 % 3") == "2"


def test_very_large_and_very_small_values_are_shown_with_an_exponent() -> None:
    assert calculate("2 ** 1000") == "1.07150860718627E+301"
    assert calculate("1 / 10 ** 12") == "1E-12"


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('whoami')",
        "open('/etc/passwd')",
        "(1).__class__",
        "[1, 2][0]",
        "'a' * 3",
        "True + 1",
        "1 if 2 else 3",
        "1 < 2",
        "lambda: 1",
        "x + 1",
    ],
)
def test_anything_but_numbers_and_allowed_functions_is_refused(expression: str) -> None:
    with pytest.raises(CalculationError):
        calculate(expression)


def test_work_that_would_not_finish_is_refused() -> None:
    with pytest.raises(CalculationError, match="지수"):
        calculate("9 ** 9 ** 9")
    with pytest.raises(CalculationError, match="너무 깁니다"):
        calculate("1+" * MAX_EXPRESSION_CHARACTERS + "1")
    with pytest.raises(CalculationError, match="복잡"):
        calculate("+".join(["1"] * 80))


def test_mistakes_are_told_in_words_the_model_can_act_on() -> None:
    with pytest.raises(CalculationError, match="0으로 나눌 수 없습니다"):
        calculate("5 / 0")
    with pytest.raises(CalculationError, match="0으로 나눌 수 없습니다"):
        calculate("5 // 0")
    with pytest.raises(CalculationError, match="쉼표 없이"):
        calculate("1,000 + 2")
    with pytest.raises(CalculationError, match="비어"):
        calculate("   ")
    with pytest.raises(CalculationError, match="읽지 못했습니다"):
        calculate("(1 + 2")
    with pytest.raises(CalculationError, match="쓸 수 없는 함수"):
        calculate("factorial(5)")
    with pytest.raises(CalculationError):
        calculate("sqrt(-1)")
    with pytest.raises(CalculationError):
        calculate("exp(100000)")


async def test_the_tool_answers_with_the_expression_and_its_value() -> None:
    tool = CalculateTool()

    output = await tool.run({"expression": " 1250000 * 0.033 / 12 "}, _context())

    assert output.text == "1250000 * 0.033 / 12 = 3437.5"
    assert output.summary == "3437.5"
    assert not output.is_error


async def test_the_tool_hands_a_failed_calculation_back_to_the_model() -> None:
    tool = CalculateTool()

    with pytest.raises(ToolError, match="0으로 나눌 수 없습니다"):
        await tool.run({"expression": "1 / 0"}, _context())


def test_the_tool_is_a_lookup_that_needs_no_approval() -> None:
    tool = CalculateTool()

    assert tool.spec.base_grade is PermissionGrade.READ
    assert tool.spec.unattended_allowed
    assert not tool.spec.reads_external
    assert (
        decide_grade(tool, {"expression": "1 + 1"}, after_external_content=True).grade
        is PermissionGrade.READ
    )
