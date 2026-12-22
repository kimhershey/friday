"""
@file clock_tools.py
@description 내장 도구(SVC-BLT) — 날짜와 시각을 알려 주는 조회 도구입니다.
@module backend.app.tools.clock_tools

지금 시각은 상황 정보에도 있지만, 다른 지역의 시각을 물을 때는 이 도구로 셈합니다.
"""

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.app.tools.base import Tool, ToolContext, ToolError, ToolOutput, ToolSpec
from shared.domain.tools import PermissionGrade, ToolGroup

# 결과 글의 마지막 줄. "몇 시야?"에 날짜까지 말하지 않게 합니다.
_ANSWER_ONLY_ASKED = "시각을 물었으면 시각만, 날짜나 요일을 물었으면 그것만 말하세요."


def say_clock(hour: int, minute: int) -> str:
    """
    시각을 오전·오후를 붙인 12시간 꼴로 적습니다(예: 오후 3시 5분, 오전 9시).

    @param hour: 시(0~23)
    @param minute: 분(0~59)
    @returns: 말로 읽기 좋은 시각
    """
    half = "오전" if hour < 12 else "오후"
    hour_12 = hour % 12 or 12
    if minute == 0:
        return f"{half} {hour_12}시"
    return f"{half} {hour_12}시 {minute}분"


_WEEKDAYS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")


class CurrentTimeTool(Tool):
    """
    지금의 날짜와 시각을 알려 주는 도구.

    @param default_timezone: 지역을 적지 않았을 때 쓰는 시간대 이름(환경변수에서 읽은 값)
    """

    def __init__(self, *, default_timezone: str) -> None:
        self._default_timezone = default_timezone
        self._spec = ToolSpec(
            name="get_current_time",
            title="시각 알아보기",
            description=(
                "지금의 날짜, 요일, 시각을 알려 줍니다. 다른 지역의 시각을 물으면 "
                "timezone에 IANA 시간대 이름(예: America/New_York)을 넣습니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "timezone": {
                        "type": "string",
                        "description": "IANA 시간대 이름. 비우면 사용자가 있는 곳의 시간대",
                        "maxLength": 64,
                    }
                },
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
        """지금 시각을 요청한 시간대로 바꿔 알려 줍니다."""
        name = arguments.get("timezone") or self._default_timezone
        try:
            zone = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ToolError(
                f"'{name}'은 알 수 없는 시간대입니다. IANA 시간대 이름으로 다시 부르세요."
            ) from error

        local = context.now.astimezone(zone)
        weekday = _WEEKDAYS[local.weekday()]
        clock = say_clock(local.hour, local.minute)
        date = f"{local.year}년 {local.month}월 {local.day}일 {weekday}"
        # 시각과 날짜를 줄을 나눠 적어, 시각만 물었을 때 날짜까지 읽지 않게 합니다.
        text = f"시각: {clock}\n날짜: {date} ({name})\n{_ANSWER_ONLY_ASKED}"
        return ToolOutput(text=text, summary=f"{date} {clock}")
