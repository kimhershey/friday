"""
@file window_positions.py
@description schema 계층 — 떠 있는 창(메뉴와 기능 창)과 판마다 따로 띄운 창을 끌어 옮긴 자리의 모양입니다(UI-17, UX-02).
@module backend.app.schemas.window_positions
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from shared.domain.display import (
    WINDOW_POSITION_MAX,
    WINDOW_POSITION_MIN,
    WINDOW_SIZE_MAX,
    WINDOW_SIZE_MIN,
)

Coordinate = Annotated[int, Field(ge=0, le=WINDOW_POSITION_MAX, strict=True)]
# 모든 모니터를 잇는 좌표. 주 모니터의 왼쪽이나 위에 있는 모니터에서는 음수입니다.
DesktopCoordinate = Annotated[
    int, Field(ge=WINDOW_POSITION_MIN, le=WINDOW_POSITION_MAX, strict=True)
]


# 창의 너비나 높이(CSS 화소).
WindowLength = Annotated[int, Field(ge=WINDOW_SIZE_MIN, le=WINDOW_SIZE_MAX, strict=True)]


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class WindowPosition(_Schema):
    """
    창의 왼쪽 위 모서리가 주 화면의 틀 안에서 놓인 자리(CSS 화소).

    @param x: 틀의 왼쪽에서 떨어진 거리
    @param y: 틀의 위쪽에서 떨어진 거리
    """

    x: Coordinate
    y: Coordinate


class WindowPositionsView(_Schema):
    """
    기억해 둔 창의 자리.

    @param positions: 창의 이름마다의 자리. 옮긴 적이 없는 창은 들어 있지 않습니다(처음 자리에 뜸).
    """

    positions: dict[str, WindowPosition]


class WindowPlace(_Schema):
    """
    판마다 따로 띄운 창의 왼쪽 위 모서리가 놓인 자리(실제 화소, 모든 모니터를 잇는 좌표).

    @param x: 주 모니터의 왼쪽 끝에서 떨어진 거리. 그 왼쪽의 모니터에서는 음수입니다.
    @param y: 주 모니터의 위쪽 끝에서 떨어진 거리. 그 위의 모니터에서는 음수입니다.
    """

    x: DesktopCoordinate
    y: DesktopCoordinate


class WindowPlacesView(_Schema):
    """
    판마다 따로 띄운 창을 옮긴 자리.

    @param places: 창의 이름마다의 자리. 옮긴 적이 없는 창은 들어 있지 않습니다(처음 자리에 뜸).
    """

    places: dict[str, WindowPlace]


class WindowShape(_Schema):
    """
    판마다 따로 띄운 창의 모양(UX-02): 접었는지, 넓혀 보는지와 끌어서 바꾼 크기.

    @param is_folded: 제목 줄만 남기고 접었는지
    @param is_expanded: 넓혀 보는지(대화 판). 다시 켜도 넓혀 둔 채로 뜹니다.
    @param width: 바꾼 너비(CSS 화소). 바꾼 적이 없으면 None이고 처음 너비로 뜹니다.
    @param height: 바꾼 높이(CSS 화소). 바꾼 적이 없으면 None이고 내용에 맞춘 높이로 뜹니다.
    """

    is_folded: StrictBool = False
    is_expanded: StrictBool = False
    width: WindowLength | None = None
    height: WindowLength | None = None


class WindowShapesView(_Schema):
    """
    판마다 따로 띄운 창의 모양.

    @param shapes: 창의 이름마다의 모양. 접거나 크기를 바꾼 적이 없는 창은 들어 있지 않습니다.
    """

    shapes: dict[str, WindowShape]
