"""
@file mcp_tools.py
@description MCP 도구 제공자(EX-03) — 검토를 마친 MCP 서버의 도구를 내장 도구와 같은 약속으로 감쌉니다.
@module backend.app.tools.mcp_tools

게이트웨이는 이 도구를 내장 도구와 똑같이 다룹니다(형식 검증, 등급, 승인, 기록).
등급은 사용자가 검토하며 정한 값이고, 서버가 붙인 주석은 등급에 쓰지 않습니다.
호출 직전의 정의 대조와 실제 호출은 MCP 서버 서비스가 합니다.
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from backend.app.ports.mcp import McpCallResult
from backend.app.services.tool_arguments import mask_secrets
from backend.app.tools.base import ActionSummary, Tool, ToolContext, ToolOutput, ToolSpec
from shared.domain.mcp import qualified_tool_name
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolCapability, ToolGroup

_TITLE = "{server} 서버의 {tool}"
_TARGET = "MCP 서버 {server}"
# PC 밖과 통신하는 서버의 호출은 활동 기록에서도 알아볼 수 있게 대상에 적습니다.
_NETWORK_TARGET = "MCP 서버 {server} (PC 밖과 통신)"
_NETWORK_IMPACT = "PC 밖과 통신하는 서버입니다. 넘긴 내용이 밖으로 나갈 수 있습니다."
_NO_DESCRIPTION = "(설명 없음)"
_CUT = "…"
_OMITTED = "\n(글이 아닌 결과 {count}개는 전하지 않았습니다)"
# 승인을 물을 때 보이는 인자의 최대 글자 수.
_MAX_DETAIL_CHARACTERS = 1000


class McpToolCaller(Protocol):
    """MCP 도구를 실제로 부르는 쪽의 약속. MCP 서버 서비스가 따릅니다."""

    async def call(
        self, server_id: uuid.UUID, tool_name: str, arguments: dict[str, Any]
    ) -> McpCallResult:
        """
        승인한 정의와 지금의 정의를 대조한 뒤 도구를 부릅니다.

        @raises ToolError 정의가 바뀌었거나, 서버에 붙지 못했거나, 쓸 수 없는 도구일 때
        """
        ...


@dataclass(frozen=True)
class McpToolBinding:
    """
    등록부에서 읽은 도구 하나.

    @param server_id: 서버의 번호
    @param server_name: 서버 이름
    @param tool_name: 서버가 알려 준 도구 이름
    @param description: 설명의 전문
    @param input_schema: 인자의 JSON 스키마
    @param grade: 사용자가 정한 등급
    @param uses_network: PC 밖과 통신하는 서버인지
    """

    server_id: uuid.UUID
    server_name: str
    tool_name: str
    description: str
    input_schema: dict[str, Any]
    grade: PermissionGrade
    uses_network: bool


class McpTool(Tool):
    """MCP 서버의 도구 하나."""

    def __init__(
        self, binding: McpToolBinding, *, caller: McpToolCaller, description_max_characters: int
    ) -> None:
        """
        @param binding: 등록부에서 읽은 도구
        @param caller: 도구를 실제로 부르는 쪽
        @param description_max_characters: 모델에 알려 주는 설명의 최대 글자 수
        """
        self._binding = binding
        self._caller = caller
        network: frozenset[ToolCapability] = frozenset()
        if binding.uses_network:
            network = frozenset({ToolCapability.NETWORK})
        self._spec = ToolSpec(
            name=qualified_tool_name(binding.server_name, binding.tool_name),
            title=_TITLE.format(server=binding.server_name, tool=binding.tool_name),
            description=_cut_description(binding.description, description_max_characters),
            parameters=binding.input_schema,
            base_grade=binding.grade,
            group=ToolGroup.MCP,
            location=ExecutionLocation.MCP,
            # 무인 실행에서는 쓰지 않습니다.
            unattended_allowed=False,
            capabilities=network,
            # 결과는 서버가 만든 글이라 믿지 않는 자료로 넘깁니다.
            reads_external=True,
            sends_external=binding.uses_network,
            # 서버가 무엇을 답에 담는지 알 수 없어 민감한 것으로 둡니다(TR-13).
            sensitive=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 서버의 어느 도구를 어떤 인자로 부르는지 요약합니다. 비밀로 보이는 인자는 가립니다."""
        masked = mask_secrets(arguments, frozenset())
        detail = json.dumps(masked, ensure_ascii=False)
        if len(detail) > _MAX_DETAIL_CHARACTERS:
            detail = f"{detail[:_MAX_DETAIL_CHARACTERS]}{_CUT}"
        target = _NETWORK_TARGET if self._binding.uses_network else _TARGET
        return ActionSummary(
            title=self._spec.title,
            target=target.format(server=self._binding.server_name),
            impact=_NETWORK_IMPACT if self._binding.uses_network else None,
            detail=detail,
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """
        서버의 도구를 부르고 결과를 글로 돌려줍니다.

        @raises ToolError 정의가 바뀌었거나, 서버에 붙지 못했거나, 서버가 시간 안에 답하지 않을 때
        """
        result = await self._caller.call(
            self._binding.server_id, self._binding.tool_name, arguments
        )
        text = result.text
        if result.omitted_blocks:
            text = f"{text}{_OMITTED.format(count=result.omitted_blocks)}"
        return ToolOutput(text=text, is_error=result.is_error)


def _cut_description(description: str, limit: int) -> str:
    """모델에 알려 줄 설명을 한도까지만 남깁니다. 비었으면 비었다고 적습니다."""
    stripped = description.strip()
    if not stripped:
        return _NO_DESCRIPTION
    if len(stripped) <= limit:
        return stripped
    return f"{stripped[:limit]}{_CUT}"
