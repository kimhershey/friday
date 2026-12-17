"""
@file tools.py
@description 실행 루프(HRN-LOOP-06) — 턴 실행기가 도구를 부를 때 기대는 인터페이스입니다.
@module harness.loop.tools

실제 구현은 백엔드의 도구 게이트웨이(SVC-TOOL)가 맡고, 작업자는 같은 약속을 HTTP로 부릅니다(IF-05).
권한 확인과 승인은 게이트웨이의 일이라 하네스는 결과만 받습니다. 평가 하네스는 모의 제공자를 꽂습니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness.engines.ports import ToolDefinition
from harness.loop.modes import ExecutionMode
from harness.messages import Source, ToolCall, Trust


@dataclass(frozen=True)
class ToolResult:
    """
    도구 실행의 결과.

    @param text: 모델에 돌려줄 글
    @param is_error: 실행이 실패했는지
    @param source: 출처(내장 도구, MCP 도구, 외부 자료)
    @param trust: 신뢰 여부. MCP 도구와 외부 자료는 신뢰하지 않습니다.
    @param sensitive: 사용자의 사적인 내용이 담길 수 있는 결과인지. 학습 데이터로 모으지 않습니다(TR-13).
    @param is_repeatable: 성공한 뒤에도 같은 인자로 다시 불러 실행해도 되는지. 아무것도 바꾸지 않는 조회와,
        지금 화면이나 페이지에 따라 하는 일이 달라지는 조작(요소 번호로 누르기 따위)만 True입니다.
        False면 같은 턴에서 같은 호출은 실패했을 때만 다시 실행합니다.
    @param operates_page: 지금 화면이나 웹 페이지를 다루는 조작인지(요소 번호로 누르기, 화면 조작). 이런 일은
        다음 단계도 같은 도구로 이어 갑니다(검색한 뒤 결과 누르기).
    @param ends_turn: 이 결과로 턴을 멈춰야 하는지. 무인 실행에서 허락하지 않은 동작이 거부되면 True이고,
        턴 실행기는 남은 도구와 모델 호출을 하지 않고 멈춥니다.
    @param arguments: 도구 쪽이 인자를 바로잡아 실행했으면 실제로 실행한 인자. 턴 실행기는 모델의 호출 기록을
        이 인자로 바꿔, 모델이 자기가 부른 인자와 결과가 어긋난다고 보고 같은 일을 되풀이하지 않게 합니다.
        바꾼 것이 없으면 None
    @param final_answer: 이 결과로 턴을 끝내고 사용자에게 그대로 할 답. 주면 턴 실행기는 남은 도구와 모델
        호출을 하지 않고 이 글을 답으로 내보냅니다. 화면 조작이 멈췄을 때처럼, 모델에 결과를 전하게 하면
        하지 못한 일의 결과를 지어내는 경우에 씁니다. 없으면 None
    """

    text: str
    is_error: bool = False
    source: Source = Source.BUILTIN_TOOL
    trust: Trust = Trust.TRUSTED
    sensitive: bool = False
    is_repeatable: bool = False
    operates_page: bool = False
    ends_turn: bool = False
    arguments: dict[str, Any] | None = None
    final_answer: str | None = None


class ToolProvider(Protocol):
    """도구 제공자의 인터페이스."""

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        """
        이 턴에서 모델에 알려 줄 도구를 내줍니다. 순서는 늘 같아야 합니다.

        무인 예약처럼 턴마다 써도 되는 도구가 다를 수 있어 턴의 번호를 함께 받습니다.
        """
        ...

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        """도구 하나를 실행합니다. 실패는 예외가 아니라 `is_error`인 결과로 돌려줍니다."""
        ...


class NullToolProvider:
    """도구가 없는 제공자. 대화만 하는 자리와 도구 단계 전의 구성에 씁니다."""

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        """도구가 없습니다."""
        return ()

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        """없는 도구를 불렀다고 알려 줍니다."""
        return ToolResult(text=f"'{call.name}' 도구는 지금 쓸 수 없습니다.", is_error=True)
