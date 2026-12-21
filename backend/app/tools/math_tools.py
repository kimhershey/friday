"""
@file math_tools.py
@description 내장 도구(SVC-BLT) — 수식을 정확히 셈하는 조회 도구입니다.
@module backend.app.tools.math_tools

언어 모델은 큰 수의 곱셈이나 비율을 암산하다 틀리곤 합니다. 셈은 이 도구가 맡고, 모델은 식만 적습니다.
아무것도 바꾸지 않는 조회(0등급)이고, PC 밖으로 나가는 것도 없습니다.
"""

from typing import Any

from backend.app.services.expression_calculator import (
    MAX_EXPRESSION_CHARACTERS,
    CalculationError,
    calculate,
)
from backend.app.tools.base import Tool, ToolContext, ToolError, ToolOutput, ToolSpec
from shared.domain.tools import PermissionGrade, ToolGroup


class CalculateTool(Tool):
    """수식 하나를 셈하는 도구."""

    def __init__(self) -> None:
        self._spec = ToolSpec(
            name="calculate",
            title="계산하기",
            description=(
                "수식을 정확히 셈합니다. 곱셈, 나눗셈, 비율, 큰 수의 셈은 암산하지 말고 이 도구로 셈합니다. "
                "expression에 식을 수와 기호로 적습니다(예: 1250000 * 0.033 / 12, 2 ** 10, 200 * 15%, "
                "sqrt(144)). 쓸 수 있는 것: + - * / // % **, 괄호, abs round min max sqrt floor ceil "
                "ln log10 log2 exp sin cos tan, pi, e. 수는 쉼표 없이 적습니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "셈할 식. 단위와 한글 없이 수와 기호만",
                        "minLength": 1,
                        "maxLength": MAX_EXPRESSION_CHARACTERS,
                    }
                },
                "required": ["expression"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.LOOKUP,
            unattended_allowed=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """식을 셈해 식과 값을 함께 알려 줍니다."""
        expression = str(arguments["expression"]).strip()
        try:
            value = calculate(expression)
        except CalculationError as error:
            raise ToolError(str(error)) from error
        return ToolOutput(text=f"{expression} = {value}", summary=value)
