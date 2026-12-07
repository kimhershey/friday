"""
@file window_positions.py
@description schema 계층 — 떠 있는 창(메뉴와 기능 창)을 끌어 옮긴 자리의 모양입니다(UI-17).
@module backend.app.schemas.window_positions
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.display import WINDOW_POSITION_MAX

Coordinate = Annotated[int, Field(ge=0, le=WINDOW_POSITION_MAX, strict=True)]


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
