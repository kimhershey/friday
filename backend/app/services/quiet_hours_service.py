"""
@file quiet_hours_service.py
@description service 계층 — 조용한 시간(쓸지, 시작과 끝, 그 시간에 울리는 것)을 맡고, 지금 소리 내어 알려도 되는지 답합니다.
@module backend.app.services.quiet_hours_service

값은 settings 테이블에 두고, 백엔드가 뜰 때 읽어 들고 있습니다. 바꾸면 바로 따릅니다.
조용한 시간에도 알람은 울립니다. 알림은 고른 값에 따라 말하거나 화면에만 띄우고,
놓친 예약의 보고와 명령 예약의 결과는 말하지 않습니다.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas.quiet_hours import (
    DEFAULT_END,
    DEFAULT_IS_ENABLED,
    DEFAULT_RINGS,
    DEFAULT_START,
    QuietHoursBody,
    QuietHoursView,
    QuietRings,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository

logger = logging.getLogger(__name__)

_PREFIX = "quiet_hours."
_ENABLED_KEY = "quiet_hours.is_enabled"
_START_KEY = "quiet_hours.start"
_END_KEY = "quiet_hours.end"
_RINGS_KEY = "quiet_hours.rings"
_CLOCK_FORMAT = "%H:%M"


def _read_clock(stored: Any, default: time) -> time:
    """저장된 값("23:00")을 시각으로 읽습니다. 모양이 다르면 처음 값을 씁니다."""
    if not isinstance(stored, str):
        return default
    try:
        return datetime.strptime(stored, _CLOCK_FORMAT).time()
    except ValueError:
        return default


def _read_rings(stored: Any) -> QuietRings:
    """저장된 값을 그 시간에 울리는 것으로 읽습니다. 모르는 값이면 처음 값을 씁니다."""
    try:
        return QuietRings(stored)
    except ValueError:
        return DEFAULT_RINGS


def is_between(moment: time, start: time, end: time) -> bool:
    """
    시각이 시작과 끝 사이인지 봅니다. 끝이 시작보다 이르면 자정을 넘기는 시간으로 봅니다.

    @param moment: 볼 시각
    @param start: 시작하는 시각(포함)
    @param end: 끝나는 시각(포함하지 않음)
    @returns: 사이에 있으면 True. 시작과 끝이 같으면 빈 시간이라 늘 False
    """
    if start <= end:
        return start <= moment < end
    return moment >= start or moment < end


class QuietHoursService:
    """
    조용한 시간 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        timezone: str,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._zone = ZoneInfo(timezone)
        self._now = now
        self._is_enabled = DEFAULT_IS_ENABLED
        self._start = DEFAULT_START
        self._end = DEFAULT_END
        self._rings = DEFAULT_RINGS

    @property
    def zone(self) -> ZoneInfo:
        """사용자의 시간대."""
        return self._zone

    # ── 지금 알려도 되는지 ─────────────────────────────────────

    @property
    def is_quiet(self) -> bool:
        """지금이 조용한 시간인지."""
        if not self._is_enabled:
            return False
        local = self._now().astimezone(self._zone).time()
        return is_between(local, self._start, self._end)

    @property
    def speaks_reminders(self) -> bool:
        """지금 알림을 소리 내어 말해도 되는지. 안 되면 화면에만 띄웁니다."""
        return not self.is_quiet or self._rings is QuietRings.ALARMS_AND_REMINDERS

    @property
    def speaks_reports(self) -> bool:
        """지금 놓친 예약의 보고와 명령 예약의 결과를 소리 내어 말해도 되는지."""
        return not self.is_quiet

    # ── 읽고 바꾸기 ───────────────────────────────────────────

    def view(self) -> QuietHoursView:
        """들고 있는 설정을 답합니다."""
        return QuietHoursView(
            is_enabled=self._is_enabled,
            start=self._start,
            end=self._end,
            rings=self._rings,
            is_quiet_now=self.is_quiet,
        )

    async def load(self) -> bool:
        """
        저장된 설정을 읽어 듭니다. 백엔드가 뜰 때 한 번 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다. 그때는 처음 값(조용한 시간을 쓰지 않음)으로 돕니다.

        @returns: 읽었으면 True
        """
        try:
            await self._read()
        except (SQLAlchemyError, OSError):
            logger.warning(
                "조용한 시간: 저장된 값을 읽지 못해 쓰지 않는 것으로 돕니다(DB에 닿지 못함)"
            )
            return False
        return True

    async def get_settings(self) -> QuietHoursView:
        """저장된 설정을 다시 읽어 답합니다."""
        await self._read()
        return self.view()

    async def update_settings(self, body: QuietHoursBody) -> QuietHoursView:
        """
        조용한 시간에서 적은 항목만 바꾸고 바로 따릅니다.

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 설정
        """
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            if body.is_enabled is not None:
                await repository.set(_ENABLED_KEY, body.is_enabled)
            if body.start is not None:
                await repository.set(_START_KEY, body.start.strftime(_CLOCK_FORMAT))
            if body.end is not None:
                await repository.set(_END_KEY, body.end.strftime(_CLOCK_FORMAT))
            if body.rings is not None:
                await repository.set(_RINGS_KEY, body.rings.value)

        view = await self.get_settings()
        logger.info(
            "조용한 시간을 바꿨습니다 (is_enabled=%s, start=%s, end=%s, rings=%s)",
            view.is_enabled,
            view.start.strftime(_CLOCK_FORMAT),
            view.end.strftime(_CLOCK_FORMAT),
            view.rings.value,
        )
        return view

    async def _read(self) -> None:
        """settings 테이블의 값을 읽어 듭니다. 없거나 모양이 다른 값은 처음 값으로 둡니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get_by_prefix(_PREFIX)
        enabled = stored.get(_ENABLED_KEY)
        self._is_enabled = enabled if isinstance(enabled, bool) else DEFAULT_IS_ENABLED
        self._start = _read_clock(stored.get(_START_KEY), DEFAULT_START)
        self._end = _read_clock(stored.get(_END_KEY), DEFAULT_END)
        self._rings = _read_rings(stored.get(_RINGS_KEY))
