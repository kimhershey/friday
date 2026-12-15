"""
@file tool_registry.py
@description 도구 게이트웨이(SVC-TOOL-01) — 쓸 수 있는 도구를 이름으로 담아 두는 등록부입니다.
@module backend.app.services.tool_registry

내장 도구와 MCP 도구가 같은 등록부에 들어갑니다. 모델에 알려 주는 순서는 등록한 순서로 늘 같습니다.
"""

from collections.abc import Sequence

from backend.app.schemas.tools import ToolList, ToolView
from backend.app.services.tool_arguments import check_schema
from backend.app.services.tool_grading import is_listed_unattended
from backend.app.tools.base import Tool
from harness.engines.ports import ToolDefinition
from shared.domain.tools import ExecutionLocation, PermissionGrade


class DuplicateToolError(Exception):
    """같은 이름의 도구를 두 번 등록할 때의 오류."""


class ToolRegistry:
    """도구 등록부."""

    def __init__(self, tools: Sequence[Tool] = ()) -> None:
        """
        @param tools: 처음부터 넣어 둘 도구
        """
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        """
        도구 하나를 등록합니다.

        @param tool: 등록할 도구
        @raises DuplicateToolError: 같은 이름의 도구가 이미 있을 때
        @raises InvalidToolSchemaError: 인자 스키마가 틀렸을 때
        @raises pydantic.ValidationError: 이름이 모델에 알려 줄 수 없는 모양일 때
        """
        spec = tool.spec
        if spec.name in self._tools:
            raise DuplicateToolError(f"'{spec.name}' 도구가 이미 등록되어 있습니다")
        check_schema(spec.name, spec.parameters)
        # 모델에 알려 줄 수 있는 모양인지 미리 확인합니다.
        _definition(tool)
        self._tools[spec.name] = tool

    def unregister(self, name: str) -> None:
        """
        도구 하나를 등록부에서 뺍니다. 없는 이름이면 아무 일도 하지 않습니다.

        @param name: 뺄 도구의 이름
        """
        self._tools.pop(name, None)

    def get(self, name: str) -> Tool | None:
        """
        이름으로 도구를 찾습니다.

        @param name: 도구 이름
        @returns: 등록된 도구, 없으면 None
        """
        return self._tools.get(name)

    def all(self) -> tuple[Tool, ...]:
        """등록한 순서대로 모든 도구를 내줍니다."""
        return tuple(self._tools.values())

    def catalog(self) -> ToolList:
        """
        화면에 보일 내장 도구의 목록을 등록한 순서대로 내줍니다. 모델용 설명과 인자 스키마는 뺍니다.

        MCP 서버의 도구는 넣지 않습니다. 그 도구는 MCP 서버 목록(서버별 검토 결과)에서 보입니다.
        """
        items = [
            ToolView(
                name=tool.spec.name,
                title=tool.spec.title,
                group=tool.spec.group,
                base_grade=tool.spec.base_grade,
            )
            for tool in self._tools.values()
            if tool.spec.location is not ExecutionLocation.MCP
        ]
        return ToolList(items=items)

    def definitions(
        self, *, unattended_grade: PermissionGrade | None = None
    ) -> tuple[ToolDefinition, ...]:
        """
        모델에 알려 줄 도구 정의를 등록한 순서대로 내줍니다.

        @param unattended_grade: 무인 실행이면 예약에 허락해 둔 가장 높은 등급. 사람이 있는 턴이면 None.
            무인 실행에는 MCP가 아닌 도구를 모두 내줍니다. 등급을 넘는 호출은 게이트웨이가 거부합니다.
        """
        is_unattended = unattended_grade is not None
        return tuple(
            _definition(tool)
            for tool in self._tools.values()
            if not is_unattended or is_listed_unattended(tool)
        )


def _definition(tool: Tool) -> ToolDefinition:
    """도구의 등록 항목에서 모델에 알려 줄 부분만 꺼냅니다."""
    spec = tool.spec
    return ToolDefinition(name=spec.name, description=spec.description, parameters=spec.parameters)
