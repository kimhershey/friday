"""
@file memory_tools.py
@description 내장 도구(SVC-BLT) — 장기 기억을 찾고, 넣고, 지우는 도구입니다.
@module backend.app.tools.memory_tools

찾기는 조회(0등급), 넣기는 가벼운 변경(1등급), 지우기는 되돌릴 수 없는 변경(3등급)입니다.
실제 읽기와 쓰기는 기억 서비스가 맡습니다.
"""

import uuid
from typing import Any

from backend.app.core.errors import ApiError
from backend.app.schemas.memories import MemoryCreateBody, MemoryView
from backend.app.services.memory_service import MemoryService
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.memories import MAX_MEMORY_CHARACTERS
from shared.domain.tools import PermissionGrade, ToolGroup

# 찾기 결과로 돌려주는 최대 건수.
_MAX_RESULTS = 20

_NOT_FOUND = "그런 기억이 없습니다. search_memories로 번호를 다시 확인하세요."


def _parse_id(value: Any) -> uuid.UUID:
    """기억의 번호를 읽습니다."""
    try:
        return uuid.UUID(str(value))
    except ValueError as error:
        raise ToolError(_NOT_FOUND) from error


class SearchMemoriesTool(Tool):
    """기억을 찾는 도구."""

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory
        self._spec = ToolSpec(
            name="search_memories",
            title="기억 찾기",
            description=(
                "사용자에 대해 기억해 둔 사실을 찾습니다. query에 찾는 말을 넣으면 그 말이 든 "
                "기억만, 비우면 최근 기억을 번호와 함께 알려 줍니다. 기억을 지우기 전에 번호를 알아볼 때도 씁니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "찾는 말. 비우면 최근 기억",
                        "maxLength": MAX_MEMORY_CHARACTERS,
                    }
                },
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.MEMORY,
            unattended_allowed=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """찾는 말이 든 기억을 새로 넣은 것부터 알려 줍니다."""
        query = str(arguments.get("query") or "").strip()
        found = await self._memory.list_memories(query=query or None)
        items = found.items[:_MAX_RESULTS]
        if not items:
            return ToolOutput(text="찾은 기억이 없습니다.", summary="0건")

        lines = [f"- [{item.id}] {item.text}" for item in items]
        return ToolOutput(text="\n".join(lines), summary=f"{len(items)}건")


class SaveMemoryTool(Tool):
    """기억을 넣는 도구."""

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory
        self._spec = ToolSpec(
            name="save_memory",
            title="기억하기",
            description=(
                "사용자가 기억해 달라고 한 사실을 오래 기억해 둡니다. "
                "한 문장으로, 누가 읽어도 알 수 있게 적습니다. 비밀번호 같은 비밀 값은 넣지 않습니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "기억할 사실 한 문장",
                        "minLength": 1,
                        "maxLength": MAX_MEMORY_CHARACTERS,
                    }
                },
                "required": ["text"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.MEMORY,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 기억하려는지 요약합니다."""
        return ActionSummary(
            title=self._spec.title,
            target=str(arguments["text"]).strip(),
            impact="기억 창에서 언제든 고치거나 지울 수 있습니다.",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """사실 하나를 기억에 넣습니다. 같은 기억이 있으면 다시 넣지 않습니다."""
        text = str(arguments["text"]).strip()
        if not text:
            raise ToolError("기억할 내용이 비어 있습니다.")
        try:
            await self._memory.add_memory(MemoryCreateBody(text=text))
        except ApiError as error:
            if error.code == "memory_duplicate":
                return ToolOutput(text="이미 기억하고 있는 내용입니다.", summary="이미 있음")
            raise ToolError("기억하지 못했습니다.") from error
        return ToolOutput(text="기억해 두었습니다.", summary="기억함")


class DeleteMemoryTool(Tool):
    """기억을 지우는 도구."""

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory
        self._spec = ToolSpec(
            name="delete_memory",
            title="기억 지우기",
            description=(
                "기억해 둔 사실 한 건을 지웁니다. memory_id에는 search_memories가 알려 준 번호를 넣습니다. "
                "지우면 되돌릴 수 없어, 사용자에게 확인을 받은 뒤에 지워집니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "memory_id": {
                        "type": "string",
                        "description": "지울 기억의 번호(search_memories의 결과에 있는 값)",
                        "minLength": 1,
                        "maxLength": 64,
                    }
                },
                "required": ["memory_id"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.IRREVERSIBLE,
            group=ToolGroup.MEMORY,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _find(self, arguments: dict[str, Any]) -> MemoryView:
        """지울 기억을 읽습니다."""
        memory_id = _parse_id(arguments["memory_id"])
        try:
            return await self._memory.get_memory(memory_id)
        except ApiError as error:
            raise ToolError(_NOT_FOUND) from error

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 기억을 지우려는지 요약합니다."""
        memory = await self._find(arguments)
        return ActionSummary(
            title=self._spec.title,
            target=memory.text,
            impact="지운 기억은 되돌릴 수 없습니다.",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """기억 한 건을 지웁니다."""
        memory = await self._find(arguments)
        try:
            await self._memory.delete_memory(memory.id)
        except ApiError as error:
            raise ToolError(_NOT_FOUND) from error
        return ToolOutput(text=f"기억을 지웠습니다: {memory.text}", summary="지움")
