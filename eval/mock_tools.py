"""
@file mock_tools.py
@description 평가 하네스(HRN-EVAL-03) — 실제 도구 대신 정해 둔 결과를 돌려주는 모의 도구 제공자입니다.
@module eval.mock_tools

도구 호출 세트를 돌릴 때 PC를 건드리지 않고, 모델이 어떤 도구를 어떤 인자로 불렀는지만 봅니다.
"""

from collections.abc import Mapping, Sequence

from eval.cases import EvalSet
from harness.engines.ports import ToolDefinition
from harness.loop.modes import ExecutionMode
from harness.loop.tools import ToolResult
from harness.messages import ToolCall


class MockToolProvider:
    """
    모의 도구 제공자.

    @param definitions: 모델에 알려 줄 도구 정의
    @param results: 도구 이름과 돌려줄 결과
    """

    def __init__(
        self, definitions: Sequence[ToolDefinition], results: Mapping[str, ToolResult]
    ) -> None:
        self._definitions = tuple(definitions)
        self._results = dict(results)
        self.calls: list[ToolCall] = []

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        """정해 둔 도구 정의를 내줍니다."""
        return self._definitions

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        """호출을 적어 두고 정해 둔 결과를 돌려줍니다."""
        self.calls.append(call)
        result = self._results.get(call.name)
        if result is None:
            return ToolResult(text=f"'{call.name}' 도구는 없습니다.", is_error=True)
        return result


def mock_tools_of(eval_set: EvalSet) -> MockToolProvider | None:
    """
    세트에 적어 둔 모의 도구로 제공자를 만듭니다.

    @param eval_set: 평가 세트
    @returns 모의 도구 제공자. 세트에 도구가 없으면 None(도구 없이 돌립니다)
    """
    if not eval_set.tools:
        return None
    definitions = [
        ToolDefinition(name=tool.name, description=tool.description, parameters=tool.parameters)
        for tool in eval_set.tools
    ]
    results = {tool.name: ToolResult(text=tool.result) for tool in eval_set.tools}
    return MockToolProvider(definitions, results)
