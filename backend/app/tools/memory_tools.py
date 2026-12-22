"""
@file memory_tools.py
@description 내장 도구(SVC-BLT) — 장기 기억을 찾고, 넣고, 지우는 도구입니다.
@module backend.app.tools.memory_tools

찾기는 조회(0등급), 넣기는 가벼운 변경(1등급), 지우기는 되돌릴 수 없는 변경(3등급)입니다.
실제 읽기와 쓰기는 기억 서비스가 맡습니다.
"""

import re
import uuid
from typing import Any

from backend.app.core.errors import ApiError
from backend.app.schemas.memories import MemoryCreateBody, MemoryView
from backend.app.services.memory_service import MemoryService
from backend.app.services.search_words import split_search_words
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

# 기억해 달라거나 기억을 고쳐 달라는 말. 이런 말이 있으면 물음표로 끝나도 넣습니다("이거 기억해 줄래?").
_ASKS_TO_SAVE = re.compile(
    r"기억해\s*(?:줘|주|줄|둬|두|놔|놓|라)|외워|저장|적어\s*(?:줘|둬|놔)|잊지\s*마|메모|바꿔|고쳐|수정"
)
# 묻는 말의 끝("내 생일이 언제야", "내가 좋아하는 색이 뭐였지").
_QUESTION_END = re.compile(
    r"(?:언제|뭐|무엇|어디|누구|몇|얼마)\S{0,6}(?:야|니|지|까|요|죠|냐|더라)\s*[.!]?\s*$"
)
# 기억해 달라고 하지 않고 물었을 때 돌려보내는 글. "내 생일이 언제야?"에 같은 기억을 또 넣곤 했습니다.
_ONLY_ASKED = (
    "사용자는 기억해 달라고 하지 않고 물었습니다. 기억에 넣지 말고, 기억 블록이나 search_memories로 "
    "찾아 답하세요."
)
# 찾기 결과로 돌려주는 최대 건수.
_MAX_RESULTS = 20
# 기억이 없을 때. 작은 모델은 "아까 내가 뭐라고 했어?"에도 기억을 찾고, 없으면 앞의 대화에 있는데도
# "기억에 없습니다"라고 답하곤 합니다.
_NOTHING_FOUND = (
    "찾은 기억이 없습니다. 이 대화에서 사용자가 앞서 한 말을 묻는 것이면, 기억이 아니라 앞의 대화를 보고 "
    "답하세요."
)
# 낱말로 찾을 때 빼는 말: 사용자나 프라이데이를 가리키는 말과 기억하라는 말.
_SELF_WORDS = frozenset(
    {
        "나",
        "내",
        "저",
        "제",
        "사용자",
        "프라이데이",
        "기억",
        "기억해",
        "기억해줘",
        "기억해 줘",
        "정보",
    }
)
_NOT_FOUND = "그런 기억이 없습니다. search_memories로 번호를 다시 확인하세요."


def _parse_id(value: Any) -> uuid.UUID:
    """기억의 번호를 읽습니다."""
    try:
        return uuid.UUID(str(value))
    except ValueError as error:
        raise ToolError(_NOT_FOUND) from error


def _search_words(query: str) -> list[str]:
    """
    기억을 낱말로 찾을 때 쓸 말을 뽑습니다. 조사를 떼고, 자기를 가리키는 말과 한 글자는 뺍니다.

    "내가 좋아하는 계절" → ["좋아하는", "계절"]
    """
    return split_search_words(query, skip=_SELF_WORDS)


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
        items = list(found.items)
        # 말 그대로는 없으면 낱말로 다시 찾습니다. 모델은 "내가 좋아하는 계절"처럼 사용자의 말투로 찾는데,
        # 기억은 "사용자가 좋아하는 계절은 가을입니다"처럼 적혀 있어 통째로는 맞지 않습니다.
        # 낱말이 가장 많이 든 기억들만 알려 줍니다("생일 언제"에는 '생일'이 든 기억).
        if not items and query:
            words = _search_words(query)
            if words:
                everything = (await self._memory.list_memories()).items
                hits = [sum(word in item.text for word in words) for item in everything]
                best = max(hits, default=0)
                if best > 0:
                    items = [
                        item for item, hit in zip(everything, hits, strict=True) if hit == best
                    ]
        items = items[:_MAX_RESULTS]
        if not items:
            return ToolOutput(text=_NOTHING_FOUND, summary="0건")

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

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        사용자가 기억해 달라고 하지 않고 물은 말이면 넣지 않고 돌려보냅니다.

        @param arguments: 형식 검증을 마친 인자
        @param request_text: 사용자가 한 말
        @returns: 모델에 돌려줄 까닭. 기억해 달라는 말이면 None
        """
        request = request_text.strip()
        if _ASKS_TO_SAVE.search(request) is not None:
            return None
        is_question = request.endswith("?") or _QUESTION_END.search(request) is not None
        if is_question:
            return _ONLY_ASKED
        return None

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
