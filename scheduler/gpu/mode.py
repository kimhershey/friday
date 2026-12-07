"""
@file mode.py
@description GPU 관리자(SCH-GPU) — 지금의 운영 모드를 settings 테이블에서 읽습니다.
@module scheduler.gpu.mode

운영 모드는 양보할 프로그램을 살피는 감시기(`yield_watch`)가 고칩니다. 추론 서버 관리자와
음성 서버 관리자가 같은 방법으로 읽도록 여기에 둡니다.
"""

from collections.abc import Awaitable, Callable

from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.operating_mode import (
    OPERATING_MODE_SETTING_KEY,
    OperatingMode,
    parse_operating_mode,
)

# 지금의 운영 모드를 읽는 함수.
ModeReader = Callable[[], Awaitable[OperatingMode]]


async def read_operating_mode(session_factory: SessionFactory) -> OperatingMode:
    """
    settings 테이블에서 지금의 운영 모드를 읽습니다. 적힌 값이 없으면 기본 모드입니다.

    @param session_factory: DB 세션을 만드는 공장
    @returns: 운영 모드
    """
    async with session_scope(session_factory) as session:
        value = await SettingsRepository(session).get(OPERATING_MODE_SETTING_KEY)
    return parse_operating_mode(value)


def build_mode_reader(session_factory: SessionFactory) -> ModeReader:
    """
    운영 모드를 읽는 함수를 만듭니다.

    @param session_factory: DB 세션을 만드는 공장
    @returns: 부를 때마다 settings 테이블을 읽는 함수
    """

    async def _read() -> OperatingMode:
        return await read_operating_mode(session_factory)

    return _read
