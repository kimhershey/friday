"""
@file briefing_tools.py
@description 내장 도구(SVC-BLT) — 브리핑(인사, 날씨, 오늘 할 일)을 알려 주고 브리핑의 지역을 정하는 도구입니다(PRO-03).
@module backend.app.tools.briefing_tools
"""

from typing import Any

from backend.app.ports.weather import WeatherUnavailableError
from backend.app.services.briefing_service import BriefingService, PlaceNotFoundError
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import PermissionGrade, ToolCapability, ToolGroup

_PLACE_PARAMETER = {"type": "string", "minLength": 1, "maxLength": 60}
# 지역을 정해 달라는 말에 들어 있는 낱말. 없으면 한 번만 다른 지역의 날씨를 물은 것으로 봅니다.
_SETTING_WORDS = (
    "바꿔",
    "바꾸",
    "정해",
    "정하",
    "설정",
    "변경",
    "살아",
    "살고",
    "사는",
    "이사",
    "기본",
    # "브리핑 지역을 서울로 해 줘", "날씨 지역은 부산으로 맞춰 줘"
    "지역을",
    "지역은",
    "로 해",
    "로 맞춰",
    "로 지정",
)
_ONLY_ASKED = (
    "사용자는 지역을 바꿔 달라고 하지 않았습니다. 다른 지역의 날씨만 물었으면 이 도구 대신 "
    "get_briefing의 place에 '{place}'을 넣어 부르세요. 사용자에게 도구를 쓰라고 말하지 말고 직접 부르세요."
)
_UNAVAILABLE = "날씨 서비스에 닿지 못했습니다. 인터넷 연결을 확인한 뒤 다시 시도하세요."


class GetBriefingTool(Tool):
    """
    지금의 브리핑을 만들어 알려 주는 도구.

    @param briefing: 브리핑 서비스
    """

    def __init__(self, *, briefing: BriefingService) -> None:
        self._briefing = briefing
        self._spec = ToolSpec(
            name="get_briefing",
            title="브리핑",
            description=(
                "인사와 함께 지금 기온과 날씨(사용자가 정한 지역), 오늘의 최고·최저 기온, "
                "오늘 남은 할 일(알람, 알림, 예약)을 모아 알려 줍니다. '브리핑 해 줘', '오늘 날씨 어때?', "
                "'지금 몇 도야?', '우산 챙겨야 해?'에 씁니다. 다른 지역의 날씨를 물으면 place에 그 지역 "
                "이름을 넣습니다. 받은 글을 줄이지 말고 그대로 전합니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "place": {
                        **_PLACE_PARAMETER,
                        "description": "이번에만 날씨를 볼 다른 지역의 이름. 비우면 정한 지역",
                    }
                },
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.LOOKUP,
            unattended_allowed=True,
            capabilities=frozenset({ToolCapability.NETWORK}),
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """브리핑 글을 만들어 돌려줍니다."""
        place = arguments.get("place")
        text = await self._briefing.compose(place=place if isinstance(place, str) else None)
        return ToolOutput(text=text, summary="브리핑")


class SetBriefingPlaceTool(Tool):
    """
    브리핑에서 날씨를 말할 지역을 정하는 도구.

    @param briefing: 브리핑 서비스
    """

    def __init__(self, *, briefing: BriefingService) -> None:
        self._briefing = briefing
        self._spec = ToolSpec(
            name="set_briefing_place",
            title="브리핑 지역 정하기",
            description=(
                "브리핑과 날씨에서 쓸 사용자의 지역을 바꿉니다. '날씨 지역을 수원으로 바꿔 줘', "
                "'나 부산 살아'처럼 지역을 정해 달라고 할 때만 씁니다. 한 번만 다른 지역의 날씨를 "
                "물으면 이 도구 대신 get_briefing의 place를 씁니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "place": {
                        **_PLACE_PARAMETER,
                        "description": "지역 이름(예: 서울, 수원, 제주시)",
                    }
                },
                "required": ["place"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.DISPLAY,
            capabilities=frozenset({ToolCapability.NETWORK}),
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 지역으로 바꾸려는지 요약합니다."""
        place = arguments.get("place")
        return ActionSummary(
            title="브리핑 지역 정하기", target=place if isinstance(place, str) else None
        )

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        지역을 정해 달라는 말이 없으면 돌려보냅니다.

        "부산 날씨 어때?"에 작은 모델이 이 도구로 사용자의 지역을 바꿔 버리곤 했습니다.
        """
        if any(word in request_text for word in _SETTING_WORDS):
            return None
        return _ONLY_ASKED.format(place=str(arguments.get("place") or "").strip())

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """지역을 찾아 적어 두고, 찾은 이름을 알려 줍니다."""
        place = arguments.get("place")
        if not isinstance(place, str) or not place.strip():
            raise ToolError("place에 지역 이름을 넣어 다시 부르세요.")
        try:
            saved, found_name = await self._briefing.set_place(place)
        except PlaceNotFoundError as error:
            raise ToolError(
                f"'{place.strip()}'이라는 지역을 찾지 못했습니다. 시나 군 이름(예: 수원시)으로 다시 말해 달라고 하세요."
            ) from error
        except WeatherUnavailableError as error:
            raise ToolError(_UNAVAILABLE) from error
        text = f"브리핑과 날씨의 지역을 '{saved.label}'({found_name})(으)로 정했습니다."
        return ToolOutput(text=text, summary=f"지역: {saved.label}")


def create_briefing_tools(*, briefing: BriefingService) -> list[Tool]:
    """
    브리핑 도구를 만들어 등록할 순서대로 내줍니다.

    @param briefing: 브리핑 서비스
    @returns: 내장 도구의 목록
    """
    return [GetBriefingTool(briefing=briefing), SetBriefingPlaceTool(briefing=briefing)]
