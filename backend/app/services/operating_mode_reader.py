"""
@file operating_mode_reader.py
@description service 계층(SVC-VOICE) — 지금의 GPU 운영 모드를 settings 테이블에서 읽습니다. 음성 턴이 대화 모델을 쓸 수 없는 까닭을 말할 때 씁니다(VR-02).
@module backend.app.services.operating_mode_reader
"""

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.exc import SQLAlchemyError

from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.operating_mode import (
    OPERATING_MODE_SETTING_KEY,
    OperatingMode,
    parse_operating_mode,
)

logger = logging.getLogger(__name__)

# 지금의 운영 모드를 읽는 함수.
OperatingModeReader = Callable[[], Awaitable[OperatingMode]]


def build_operating_mode_reader(session_factory: SessionFactory) -> OperatingModeReader:
    """
    운영 모드를 읽는 함수를 만듭니다.

    @param session_factory: DB 세션을 만드는 공장
    @returns: 부를 때마다 settings 테이블을 읽는 함수. 읽지 못하면 일반 모드로 봅니다.
    """

    async def _read() -> OperatingMode:
        try:
            async with session_scope(session_factory) as session:
                value = await SettingsRepository(session).get(OPERATING_MODE_SETTING_KEY)
        except (SQLAlchemyError, OSError):
            logger.warning("운영 모드를 읽지 못해 일반 모드로 봅니다")
            return OperatingMode.NORMAL
        return parse_operating_mode(value)

    return _read
