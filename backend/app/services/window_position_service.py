"""
@file window_position_service.py
@description service 계층 — 떠 있는 창(메뉴와 기능 창)을 끌어 옮긴 자리를 창마다 기억하고, 처음 자리로 되돌립니다(UI-17).
@module backend.app.services.window_position_service

자리는 settings 테이블의 키 하나에 창의 이름마다 적어 둡니다. 화면(표시 창)은 다시 띄울 때마다
브라우저의 저장소가 남는다는 보장이 없어, 화면이 아니라 여기에 둡니다.
"""

import logging
from typing import Any

from fastapi import status
from pydantic import ValidationError

from backend.app.core.errors import ApiError
from backend.app.schemas.window_positions import WindowPosition, WindowPositionsView
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import FLOATING_WINDOW_NAMES

logger = logging.getLogger(__name__)

# 창의 자리를 적어 두는 settings 테이블의 키.
WINDOW_POSITIONS_KEY = "hud.window_positions"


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

    async def reset(self) -> WindowPositionsView:
        """기억해 둔 자리를 모두 지웁니다. 창은 다음부터 처음 자리에 뜹니다."""
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).delete(WINDOW_POSITIONS_KEY)
        logger.info("창의 자리를 처음으로 되돌렸습니다.")
        return WindowPositionsView(positions={})
