"""
@file wake_keeper.py
@description 작업 실행기(SCH-PWR-01) — 예약의 시각보다 조금 먼저 PC를 깨우고, 울리거나 수행하는 동안 PC가 잠들지 않게 합니다(SC-05, PW-02).
@module scheduler.power.wake_keeper

간격마다 두 가지를 맞춥니다.
- 깨우기 타이머: "PC를 깨워서" 하기로 한 예약과 미뤄 둔 알람 가운데 가장 먼저 오는 시각보다 조금 먼저.
- 붙들기: 깨운 뒤 예약의 시각이 될 때까지와, 울리거나 수행하는 동안. 타이머로 깨어난 PC는
  아무도 쓰지 않으면 곧 다시 잠들기 때문입니다.
건 시각과, 걸지 못한 까닭은 settings 테이블에 적어 백엔드가 예약 창에 알리게 합니다.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from scheduler.power.ports import AwakeLevel, AwakeLock, WakeTimer, WakeTimerUnsupportedError
from shared.config.settings import WakeSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.schedules import RunStatus
from shared.domain.wake_status import WAKE_STATUS_SETTING_KEY, WakeStatus, WakeTimerState

logger = logging.getLogger(__name__)


def plan_wake(
    now: datetime, upcoming: list[datetime | None], *, lead: timedelta
) -> datetime | None:
    """
    깨우기 타이머를 걸 시각을 정합니다.

    @param now: 지금 시각
    @param upcoming: PC가 깨어 있어야 하는 시각들. 없는 것은 None
    @param lead: 그 시각보다 이만큼 먼저 깨웁니다.
    @returns: 걸 시각. 앞으로 깨울 일이 없으면 None. 이미 깨울 때가 된 것은 걸지 않습니다(지금 깨어 있음).
    """
    targets = [moment - lead for moment in upcoming if moment is not None]
    ahead = [target for target in targets if target > now]
    return min(ahead) if ahead else None


def plan_awake(
    now: datetime,
    upcoming: list[datetime | None],
    active: set[RunStatus],
    *,
    lead: timedelta,
) -> AwakeLevel:
    """
    지금 PC를 얼마나 깨워 둘지 정합니다.

    @param now: 지금 시각
    @param upcoming: PC가 깨어 있어야 하는 시각들. 없는 것은 None
    @param active: 울리거나 수행하고 있거나 그러기를 기다리는 수행 기록의 상태
    @param lead: 예약보다 이만큼 먼저부터 깨워 둡니다.
    @returns: 울리는 것이 있으면 화면까지, 곧 할 일이나 하고 있는 일이 있으면 잠들지 않게만, 없으면 놓음
    """
    if RunStatus.RINGING in active:
        return AwakeLevel.DISPLAY
    is_due_soon = any(moment is not None and moment - lead <= now for moment in upcoming)
    if active or is_due_soon:
        return AwakeLevel.SYSTEM
    return AwakeLevel.NONE


class WakeKeeper:
    """
    PC를 깨우고 깨워 두는 부분.

    @param session_factory: DB 세션을 만드는 공장
    @param timer: 깨우기 타이머
    @param lock: 잠들지 않게 붙드는 것
    @param settings: 먼저 깨우는 시간과 살피는 간격
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        timer: WakeTimer,
        lock: AwakeLock,
        settings: WakeSettings,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._timer = timer
        self._lock = lock
        self._settings = settings
        self._now = now
        # 마지막으로 맞춘 것. 달라졌을 때만 운영체제를 다시 부릅니다.
        self._status: WakeStatus | None = None
        self._level = AwakeLevel.NONE

    @property
    def status(self) -> WakeStatus | None:
        """마지막으로 맞춘 깨우기 타이머의 상태. 아직 살피지 않았으면 None."""
        return self._status

    @property
    def level(self) -> AwakeLevel:
        """지금 PC를 깨워 두는 정도."""
        return self._level

    async def tick(self) -> None:
        """깨울 시각과 깨워 둘 일을 한 번 살펴, 달라진 것을 운영체제에 맞춥니다."""
        now = self._now()
        lead = timedelta(seconds=self._settings.lead_seconds)
        since = now - timedelta(seconds=self._settings.hold_seconds)

        # 1) 깨어 있어야 하는 시각과, 지금 하고 있는 일을 읽습니다.
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            upcoming = [await repository.next_wake_at(), await repository.next_snoozed_ring_at()]
            active = await repository.active_run_statuses(since=since)

        # 2) 깨우기 타이머를 맞추고, 달라졌으면 백엔드가 읽을 자리에 적습니다.
        status = self._arm(plan_wake(now, upcoming, lead=lead), now)
        if status is not None:
            self._status = status
            async with session_scope(self._session_factory) as session:
                await SettingsRepository(session).set(WAKE_STATUS_SETTING_KEY, status.to_setting())

        # 3) 붙드는 정도를 맞춥니다.
        self._hold(plan_awake(now, upcoming, active, lead=lead))

    def _arm(self, wake_at: datetime | None, now: datetime) -> WakeStatus | None:
        """
        깨우기 타이머를 그 시각으로 맞춥니다.

        @returns: 새 상태. 앞서 맞춘 것과 같아 아무것도 하지 않았으면 None
        """
        previous = self._status
        if previous is not None and previous.wake_at == wake_at:
            return None

        # 깨울 일이 없어졌으면 거둡니다.
        if wake_at is None:
            try:
                self._timer.cancel()
            except OSError:
                logger.warning("깨우기 타이머를 거두지 못했습니다", exc_info=True)
            return WakeStatus(state=WakeTimerState.IDLE, wake_at=None, updated_at=now)

        try:
            self._timer.set(wake_at)
        except WakeTimerUnsupportedError as error:
            logger.warning("깨우기 타이머를 걸지 못했습니다: %s", error)
            state = WakeTimerState.UNSUPPORTED
        except OSError:
            logger.warning("깨우기 타이머를 걸다 오류가 났습니다", exc_info=True)
            state = WakeTimerState.FAILED
        else:
            logger.info("깨우기 타이머를 걸었습니다: %s", wake_at.isoformat())
            state = WakeTimerState.ARMED
        return WakeStatus(state=state, wake_at=wake_at, updated_at=now)

    def _hold(self, level: AwakeLevel) -> None:
        """붙드는 정도가 달라졌으면 운영체제에 알립니다."""
        if level is self._level:
            return
        try:
            self._lock.hold(level)
        except OSError:
            logger.warning("PC를 깨워 두는 정도를 바꾸지 못했습니다", exc_info=True)
            return
        self._level = level

    def release(self) -> None:
        """붙들고 있던 것을 놓습니다. 깨우기 타이머는 그대로 둡니다(내려가는 동안에도 PC를 깨울 수 있게)."""
        self._hold(AwakeLevel.NONE)

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 간격마다 살핍니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        try:
            while not stop_event.is_set():
                try:
                    await self.tick()
                except Exception:
                    # 한 번 살피지 못해도 다음에 다시 봅니다. 알람을 울리는 다른 부분까지 내리지 않습니다.
                    logger.exception("깨울 시각을 살피다 오류가 났습니다")
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=self._settings.tick_seconds)
                except TimeoutError:
                    continue
        finally:
            self.release()
