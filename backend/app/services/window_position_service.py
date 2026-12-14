"""
@file window_position_service.py
@description service 계층 — 떠 있는 창(메뉴와 기능 창)을 끌어 옮긴 자리를 창마다 기억하고, 처음 자리로 되돌립니다(UI-17).
@module backend.app.services.window_position_service

자리는 settings 테이블의 키 하나에 창의 이름마다 적어 둡니다. 화면(표시 창)은 다시 띄울 때마다
브라우저의 저장소가 남는다는 보장이 없어, 화면이 아니라 여기에 둡니다.

판마다 창을 따로 띄울 때(UX-01~03)의 자리는 다른 키에 따로 둡니다. 한 화면 안의 자리(CSS 화소)와
모든 모니터를 잇는 좌표(실제 화소)는 재는 기준이 달라 섞어 쓸 수 없습니다. "처음 자리로"는 둘 다 지웁니다.
따로 띄운 창을 접었는지와 끌어서 바꾼 크기(UX-02)도 키 하나에 창마다 두고, "처음 자리로"가 함께 지웁니다.
"""

import logging
from typing import Any

from fastapi import status
from pydantic import ValidationError

from backend.app.core.errors import ApiError
from backend.app.schemas.window_positions import (
    WindowPlace,
    WindowPlacesView,
    WindowPosition,
    WindowPositionsView,
    WindowShape,
    WindowShapesView,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import (
    FLOATING_WINDOW_NAMES,
    PLACED_WINDOW_NAMES,
    SHAPED_WINDOW_NAMES,
)

logger = logging.getLogger(__name__)

# 창의 자리를 적어 두는 settings 테이블의 키.
WINDOW_POSITIONS_KEY = "hud.window_positions"
# 판마다 따로 띄운 창의 자리를 적어 두는 키.
WINDOW_PLACES_KEY = "hud.window_places"
# 판마다 따로 띄운 창의 모양(접었는지, 바꾼 크기)을 적어 두는 키.
WINDOW_SHAPES_KEY = "hud.window_shapes"


def _read_positions(stored: Any) -> dict[str, WindowPosition]:
    """저장된 값에서 아는 창의 올바른 자리만 읽습니다. 그 밖의 것은 없는 것으로 봅니다."""
    if not isinstance(stored, dict):
        return {}
    positions: dict[str, WindowPosition] = {}
    for name, raw in stored.items():
        if name not in FLOATING_WINDOW_NAMES:
            continue
        try:
            positions[name] = WindowPosition.model_validate(raw)
        except ValidationError:
            continue
    return positions


def _read_places(stored: Any) -> dict[str, WindowPlace]:
    """저장된 값에서 아는 창의 올바른 자리만 읽습니다. 그 밖의 것은 없는 것으로 봅니다."""
    if not isinstance(stored, dict):
        return {}
    places: dict[str, WindowPlace] = {}
    for name, raw in stored.items():
        if name not in PLACED_WINDOW_NAMES:
            continue
        try:
            places[name] = WindowPlace.model_validate(raw)
        except ValidationError:
            continue
    return places


def _read_shapes(stored: Any) -> dict[str, WindowShape]:
    """저장된 값에서 아는 창의 올바른 모양만 읽습니다. 그 밖의 것은 없는 것으로 봅니다."""
    if not isinstance(stored, dict):
        return {}
    shapes: dict[str, WindowShape] = {}
    for name, raw in stored.items():
        if name not in SHAPED_WINDOW_NAMES:
            continue
        try:
            shapes[name] = WindowShape.model_validate(raw)
        except ValidationError:
            continue
    return shapes


class WindowPositionService:
    """창의 자리 서비스."""

    def __init__(self, *, session_factory: SessionFactory) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        """
        self._session_factory = session_factory

    async def read(self) -> WindowPositionsView:
        """기억해 둔 창의 자리를 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(WINDOW_POSITIONS_KEY)
        return WindowPositionsView(positions=_read_positions(stored))

    async def move(self, window: str, position: WindowPosition) -> WindowPositionsView:
        """
        창 하나를 옮긴 자리를 기억합니다. 다른 창의 자리는 그대로 둡니다.

        @param window: 창의 이름
        @param position: 옮긴 자리
        @returns: 바꾼 뒤의 자리들
        @raises ApiError: 모르는 창일 때(404)
        """
        if window not in FLOATING_WINDOW_NAMES:
            raise ApiError(status.HTTP_404_NOT_FOUND, "unknown_window", "모르는 창입니다.")
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            positions = _read_positions(await settings.get(WINDOW_POSITIONS_KEY))
            positions[window] = position
            stored = {name: place.model_dump() for name, place in positions.items()}
            await settings.set(WINDOW_POSITIONS_KEY, stored)
        return WindowPositionsView(positions=positions)

    async def read_places(self) -> WindowPlacesView:
        """판마다 따로 띄운 창을 옮긴 자리를 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(WINDOW_PLACES_KEY)
        return WindowPlacesView(places=_read_places(stored))

    async def move_place(self, window: str, place: WindowPlace) -> WindowPlacesView:
        """
        따로 띄운 창 하나를 옮긴 자리를 기억합니다. 다른 창의 자리는 그대로 둡니다.

        @param window: 창의 이름(판, 메뉴, 기능 창)
        @param place: 옮긴 자리
        @returns: 바꾼 뒤의 자리들
        @raises ApiError: 모르는 창일 때(404)
        """
        if window not in PLACED_WINDOW_NAMES:
            raise ApiError(status.HTTP_404_NOT_FOUND, "unknown_window", "모르는 창입니다.")
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            places = _read_places(await settings.get(WINDOW_PLACES_KEY))
            places[window] = place
            stored = {name: kept.model_dump() for name, kept in places.items()}
            await settings.set(WINDOW_PLACES_KEY, stored)
        return WindowPlacesView(places=places)

    async def read_shapes(self) -> WindowShapesView:
        """판마다 따로 띄운 창의 모양(접었는지, 바꾼 크기)을 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(WINDOW_SHAPES_KEY)
        return WindowShapesView(shapes=_read_shapes(stored))

    async def reshape(self, window: str, shape: WindowShape) -> WindowShapesView:
        """
        따로 띄운 창 하나의 모양을 기억합니다. 다른 창의 모양은 그대로 둡니다.
        처음 모양(펴져 있고 크기를 바꾸지 않음)으로 돌아오면 적어 둔 것을 지웁니다.

        @param window: 창의 이름(제목 줄이 있는 판, 메뉴, 기능 창)
        @param shape: 접었는지와 바꾼 크기
        @returns: 바꾼 뒤의 모양들
        @raises ApiError: 모르는 창일 때(404)
        """
        if window not in SHAPED_WINDOW_NAMES:
            raise ApiError(status.HTTP_404_NOT_FOUND, "unknown_window", "모르는 창입니다.")
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            shapes = _read_shapes(await settings.get(WINDOW_SHAPES_KEY))
            if shape == WindowShape():
                shapes.pop(window, None)
            else:
                shapes[window] = shape
            stored = {name: kept.model_dump() for name, kept in shapes.items()}
            await settings.set(WINDOW_SHAPES_KEY, stored)
        return WindowShapesView(shapes=shapes)

    async def reset(self) -> WindowPositionsView:
        """기억해 둔 자리와 모양을 모두 지웁니다. 창은 다음부터 처음 자리에 처음 크기로 뜹니다."""
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            await settings.delete(WINDOW_POSITIONS_KEY)
            await settings.delete(WINDOW_PLACES_KEY)
            await settings.delete(WINDOW_SHAPES_KEY)
        logger.info("창의 자리와 모양을 처음으로 되돌렸습니다.")
        return WindowPositionsView(positions={})
