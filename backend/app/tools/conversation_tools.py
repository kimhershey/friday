"""
@file conversation_tools.py
@description 내장 도구(SVC-BLT) — 지난 대화에서 사용자가 한 말과 프라이데이의 답을 찾는 조회 도구입니다.
@module backend.app.tools.conversation_tools

조회(0등급)이고 PC 밖으로 나가는 것은 없습니다. 실제 찾기는 지난 대화 찾기 서비스가 맡습니다.
결과에는 사용자의 사적인 말이 담기므로 학습 데이터로 모으지 않습니다(TR-13).
"""

from typing import Any
from zoneinfo import ZoneInfo

from backend.app.services.conversation_search_service import (
    ConversationSearchService,
    FoundExchange,
)
from backend.app.tools.base import Tool, ToolContext, ToolOutput, ToolSpec
from shared.domain.tools import PermissionGrade, ToolGroup

# 찾는 말의 최대 길이(글자).
_MAX_QUERY_CHARACTERS = 100
# 찾은 것이 없을 때. 작은 모델은 바로 앞의 대화를 두고도 이 도구를 부르곤 합니다.
_NOTHING_FOUND = (
    "지난 대화에서 찾지 못했습니다. 지금 보이는 대화에 있는 내용이면 그것을 보고 답하고, 아니면 "
    "찾지 못했다고 말하세요. 다른 낱말로 한 번 더 찾아볼 수도 있습니다."
)
_NO_TITLE = "제목 없는 대화"


def _describe(order: int, found: FoundExchange, zone: ZoneInfo) -> str:
    """찾은 턴 하나를 모델이 읽을 글로 적습니다."""
    local = found.spoken_at.astimezone(zone)
    title = found.title or _NO_TITLE
    lines = [f'{order}. {local.year}년 {local.month}월 {local.day}일, 대화 "{title}"']
    if found.question:
        lines.append(f"   사용자: {found.question}")
    if found.answer:
        lines.append(f"   프라이데이: {found.answer}")
    return "\n".join(lines)


class SearchConversationsTool(Tool):
    """
    지난 대화를 찾는 도구.

    @param history: 지난 대화 찾기 서비스
    @param timezone: 날짜를 적을 때 쓰는 사용자의 시간대 이름(환경변수에서 읽은 값)
    """

    def __init__(self, *, history: ConversationSearchService, timezone: str) -> None:
        self._history = history
        self._zone = ZoneInfo(timezone)
        self._spec = ToolSpec(
            name="search_conversations",
            title="지난 대화 찾기",
            description=(
                "지난 대화에서 사용자가 한 말과 프라이데이가 한 답을 낱말로 찾습니다. '지난번에 말한', "
                "'전에 알려 준'처럼 지금 보이는 대화에 없는 옛 내용을 물을 때 씁니다. query에는 찾을 "
                "낱말을 한두 개만 넣습니다(예: 제주도 숙소). 사용자에 대해 기억해 둔 사실은 "
                "search_memories로 찾습니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "찾을 낱말 한두 개",
                        "minLength": 1,
                        "maxLength": _MAX_QUERY_CHARACTERS,
                    }
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.MEMORY,
            unattended_allowed=True,
            sensitive=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """낱말이 든 지난 턴을 가장 잘 맞는 것부터 알려 줍니다."""
        query = str(arguments["query"]).strip()
        found = await self._history.search(query, current_conversation_id=context.conversation_id)
        if not found:
            return ToolOutput(text=_NOTHING_FOUND, summary="0건")
        described = [_describe(order, item, self._zone) for order, item in enumerate(found, 1)]
        return ToolOutput(text="\n".join(described), summary=f"{len(found)}건")
