"""
@file test_wake_keeper.py
@description PC 깨우기(SCH-PWR-01)가 깨우기 타이머를 예약보다 먼저 걸고, 울리거나 수행하는 동안 PC를 깨워 두는지 실제 PostgreSQL로 확인합니다(SC-05, PW-02).
@module scheduler.tests.test_wake_keeper
"""

import asyncio
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.power.ports import AwakeLevel, WakeTimerUnsupportedError
from scheduler.power.wake_keeper import WakeKeeper, plan_awake, plan_wake
from scheduler.power.windows_wake import (
    NoAwakeLock,
    UnsupportedWakeTimer,
    build_awake_lock,
    build_wake_timer,
    execution_state,
    to_filetime,
)
from shared.config.settings import WakeSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.db.tables.settings import SettingRow
from shared.domain.schedules import RunStatus
from shared.domain.wake_status import (
    WAKE_STATUS_SETTING_KEY,
    WakeStatus,
    WakeTimerState,
    parse_wake_status,
)

pytestmark = pytest.mark.db

# 서울의 2026년 12월 4일 금요일 오전 6시와 7시.
_SIX = datetime(2026, 12, 3, 21, 0, tzinfo=UTC)
_SEVEN = _SIX + timedelta(hours=1)
_LEAD = timedelta(seconds=120)


class _Clock:
    """테스트가 돌리는 시계."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class _Timer:
    """건 시각을 적어 두는 가짜 깨우기 타이머."""

    def __init__(self) -> None:
        self.calls: list[datetime | None] = []
        self.error: Exception | None = None

    def set(self, at: datetime) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append(at)

    def cancel(self) -> None:
        self.calls.append(None)


class _Lock:
    """붙든 정도를 적어 두는 가짜."""

    def __init__(self) -> None:
        self.levels: list[AwakeLevel] = []
        self.error: OSError | None = None

    def hold(self, level: AwakeLevel) -> None:
        if self.error is not None:
            raise self.error
        self.levels.append(level)


# ── 계산 ────────────────────────────────────────────────


def test_the_timer_is_planned_ahead_of_the_earliest_time() -> None:
    later = _SEVEN + timedelta(hours=3)

    assert plan_wake(_SIX, [later, _SEVEN], lead=_LEAD) == _SEVEN - _LEAD
    assert plan_wake(_SIX, [None, None], lead=_LEAD) is None


def test_a_time_already_within_the_lead_is_not_planned() -> None:
    # 깨울 때가 이미 된 예약은 걸지 않고(지금 깨어 있음), 그다음 것을 겁니다.
    now = _SEVEN - timedelta(seconds=60)
    later = _SEVEN + timedelta(hours=3)

    assert plan_wake(now, [_SEVEN, None], lead=_LEAD) is None
    assert plan_wake(now, [_SEVEN, later], lead=_LEAD) == later - _LEAD


def test_how_far_the_pc_is_kept_awake() -> None:
    soon = _SEVEN - timedelta(seconds=60)

    assert plan_awake(_SIX, [_SEVEN], set(), lead=_LEAD) is AwakeLevel.NONE
    assert plan_awake(soon, [_SEVEN], set(), lead=_LEAD) is AwakeLevel.SYSTEM
    assert plan_awake(_SIX, [None], {RunStatus.PENDING}, lead=_LEAD) is AwakeLevel.SYSTEM
    assert plan_awake(_SIX, [None], {RunStatus.RUNNING}, lead=_LEAD) is AwakeLevel.SYSTEM
    ringing = {RunStatus.RINGING, RunStatus.RUNNING}
    assert plan_awake(_SIX, [None], ringing, lead=_LEAD) is AwakeLevel.DISPLAY


def test_a_time_becomes_a_windows_time() -> None:
    # 1601년 1월 1일부터 센 100나노초. 1970년 1월 1일은 116444736000000000입니다.
    assert to_filetime(datetime(1970, 1, 1, tzinfo=UTC)) == 116_444_736_000_000_000
    seoul = datetime.fromisoformat("2026-12-04T07:00:00.5+09:00")
    assert to_filetime(seoul) == to_filetime(_SEVEN) + 5_000_000

    with pytest.raises(ValueError, match="시간대"):
        to_filetime(datetime(2026, 12, 4, 7, 0))


def test_the_awake_level_becomes_windows_flags() -> None:
    assert execution_state(AwakeLevel.NONE) == 0x80000000
    assert execution_state(AwakeLevel.SYSTEM) == 0x80000001
    assert execution_state(AwakeLevel.DISPLAY) == 0x80000003


@pytest.mark.skipif(sys.platform == "win32", reason="Windows에서는 실제 구현을 내줍니다.")
def test_other_systems_say_they_cannot_wake_the_pc() -> None:
    timer = build_wake_timer()
    lock = build_awake_lock()

    assert isinstance(timer, UnsupportedWakeTimer)
    assert isinstance(lock, NoAwakeLock)
    with pytest.raises(WakeTimerUnsupportedError):
        timer.set(_SEVEN)
    timer.cancel()
    lock.hold(AwakeLevel.DISPLAY)


def test_the_state_is_read_back_from_the_settings_table() -> None:
    status = WakeStatus(state=WakeTimerState.ARMED, wake_at=_SEVEN, updated_at=_SIX)

    assert parse_wake_status(status.to_setting()) == status
    idle = WakeStatus(state=WakeTimerState.IDLE, wake_at=None, updated_at=_SIX)
    assert parse_wake_status(idle.to_setting()) == idle

    for broken in (None, "armed", {"state": "sleeping", "updated_at": _SIX.isoformat()}, {}):
        assert parse_wake_status(broken) is None
    assert parse_wake_status({"state": "idle", "updated_at": "2026-12-04T07:00:00"}) is None


# ── 살피기 (실제 PostgreSQL) ────────────────────────────────────


async def _clear(factory: SessionFactory) -> None:
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
        await session.execute(delete(ScheduleRow))
        await session.execute(delete(SettingRow).where(SettingRow.key == WAKE_STATUS_SETTING_KEY))


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    await _clear(factory)
    yield factory
    await _clear(factory)


@pytest.fixture
def now() -> _Clock:
    return _Clock(_SIX)


@pytest.fixture
def timer() -> _Timer:
    return _Timer()


@pytest.fixture
def lock() -> _Lock:
    return _Lock()


@pytest.fixture
def keeper(session_factory: SessionFactory, timer: _Timer, lock: _Lock, now: _Clock) -> WakeKeeper:
    return WakeKeeper(
        session_factory=session_factory,
        timer=timer,
        lock=lock,
        settings=WakeSettings(
            lead_seconds=120, tick_seconds=0.01, hold_seconds=3600, _env_file=None
        ),
        now=now,
    )


async def _add(factory: SessionFactory, **values: Any) -> ScheduleRow:
    """매일 오전 7시에 PC를 깨워 울리는 알람을 바탕으로 예약 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
        "repeat": "daily",
        "at_time": time(7),
        "weekdays": [],
        "wakes_pc": True,
        "next_run_at": _SEVEN,
    }
    async with session_scope(factory) as session:
        return await SchedulesRepository(session).add(ScheduleRow(**{**defaults, **values}))


async def _add_run(factory: SessionFactory, **values: Any) -> ScheduleRunRow:
    """오전 7시에 돌아온 알람의 수행 기록을 바탕으로 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
        "expected_at": _SEVEN,
        "status": RunStatus.PENDING.value,
        "created_at": _SEVEN,
    }
    async with session_scope(factory) as session:
        return await SchedulesRepository(session).add_run(ScheduleRunRow(**{**defaults, **values}))


async def _stored(factory: SessionFactory) -> WakeStatus | None:
    async with session_scope(factory) as session:
        return parse_wake_status(await SettingsRepository(session).get(WAKE_STATUS_SETTING_KEY))


async def test_the_timer_is_set_two_minutes_before_the_alarm(
    keeper: WakeKeeper, timer: _Timer, lock: _Lock, session_factory: SessionFactory
) -> None:
    await _add(session_factory)

    await keeper.tick()
    await keeper.tick()

    # 같은 시각은 한 번만 겁니다.
    assert timer.calls == [_SEVEN - _LEAD]
    assert lock.levels == []
    stored = await _stored(session_factory)
    assert stored == WakeStatus(state=WakeTimerState.ARMED, wake_at=_SEVEN - _LEAD, updated_at=_SIX)


async def test_only_schedules_that_wake_the_pc_and_are_on_count(
    keeper: WakeKeeper, timer: _Timer, session_factory: SessionFactory
) -> None:
    await _add(session_factory, wakes_pc=False)
    await _add(session_factory, is_enabled=False)
    await _add(session_factory, kind="command", command="뉴스 요약", next_run_at=_SEVEN + _LEAD)

    await keeper.tick()

    assert timer.calls == [_SEVEN]


async def test_the_timer_follows_changes_and_is_cancelled_when_nothing_is_left(
    keeper: WakeKeeper, timer: _Timer, session_factory: SessionFactory
) -> None:
    await keeper.tick()
    assert timer.calls == [None]
    assert (await _stored(session_factory)) == WakeStatus(
        state=WakeTimerState.IDLE, wake_at=None, updated_at=_SIX
    )

    row = await _add(session_factory)
    await keeper.tick()

    # 더 이른 예약이 생기면 그 시각으로 다시 겁니다.
    earlier = _SEVEN - timedelta(minutes=30)
    await _add(session_factory, title="약", kind="reminder", next_run_at=earlier)
    await keeper.tick()

    async with session_scope(session_factory) as session:
        await session.execute(delete(ScheduleRow))
    await keeper.tick()

    assert timer.calls == [None, _SEVEN - _LEAD, earlier - _LEAD, None]
    assert row.id is not None


async def test_the_pc_is_kept_awake_from_the_wake_until_the_work_is_done(
    keeper: WakeKeeper,
    timer: _Timer,
    lock: _Lock,
    now: _Clock,
    session_factory: SessionFactory,
) -> None:
    row = await _add(session_factory, kind="command", command="뉴스 요약")
    await keeper.tick()

    # 타이머로 깨어난 뒤: 예약의 시각이 될 때까지 잠들지 않게 붙듭니다.
    now.now = _SEVEN - timedelta(seconds=100)
    await keeper.tick()
    assert lock.levels == [AwakeLevel.SYSTEM]

    # 시각이 되어 예약 시계가 수행 기록을 넣고 다음 시각을 적었습니다. 수행하는 동안에도 붙듭니다.
    now.now = _SEVEN + timedelta(seconds=1)
    async with session_scope(session_factory) as session:
        stored = await SchedulesRepository(session).get(row.id)
        assert stored is not None
        stored.next_run_at = _SEVEN + timedelta(days=1)
    run = await _add_run(session_factory, kind="command", status=RunStatus.RUNNING.value)
    await keeper.tick()
    assert lock.levels == [AwakeLevel.SYSTEM]
    assert timer.calls[-1] == _SEVEN + timedelta(days=1) - _LEAD

    # 끝나면 놓습니다.
    async with session_scope(session_factory) as session:
        finished = await SchedulesRepository(session).get_run(run.id)
        assert finished is not None
        finished.status = RunStatus.SUCCEEDED.value
    await keeper.tick()
    assert lock.levels == [AwakeLevel.SYSTEM, AwakeLevel.NONE]


async def test_the_screen_is_kept_on_while_something_rings(
    keeper: WakeKeeper, lock: _Lock, now: _Clock, session_factory: SessionFactory
) -> None:
    now.now = _SEVEN + timedelta(seconds=5)
    run = await _add_run(session_factory, status=RunStatus.RINGING.value, ring_at=_SEVEN)

    await keeper.tick()
    assert lock.levels == [AwakeLevel.DISPLAY]

    # "5분만 더": 다시 울릴 시각에 깨우기 타이머를 걸고, 그 직전까지는 놓습니다.
    again = _SEVEN + timedelta(minutes=5)
    async with session_scope(session_factory) as session:
        snoozed = await SchedulesRepository(session).get_run(run.id)
        assert snoozed is not None
        snoozed.status = RunStatus.SNOOZED.value
        snoozed.ring_at = again
    await keeper.tick()

    assert lock.levels == [AwakeLevel.DISPLAY, AwakeLevel.NONE]
    assert keeper.status is not None
    assert keeper.status.wake_at == again - _LEAD


async def test_a_run_left_open_for_too_long_does_not_keep_the_pc_awake(
    keeper: WakeKeeper, lock: _Lock, now: _Clock, session_factory: SessionFactory
) -> None:
    # 백엔드가 내려가 있어 끝나지 않은 채 남은 기록.
    now.now = _SEVEN + timedelta(hours=2)
    await _add_run(session_factory, kind="command", status=RunStatus.PENDING.value)

    await keeper.tick()

    assert lock.levels == []
    assert keeper.level is AwakeLevel.NONE


async def test_a_pc_that_cannot_be_woken_is_recorded(
    keeper: WakeKeeper, timer: _Timer, session_factory: SessionFactory
) -> None:
    await _add(session_factory)
    timer.error = WakeTimerUnsupportedError("지원하지 않음")

    await keeper.tick()
    await keeper.tick()

    stored = await _stored(session_factory)
    assert stored is not None
    assert (stored.state, stored.wake_at) == (WakeTimerState.UNSUPPORTED, _SEVEN - _LEAD)

    # 걸다가 난 오류는 실패로 적고, 다른 시각이 되면 다시 걸어 봅니다.
    timer.error = OSError("고장")
    await _add(session_factory, title="약", next_run_at=_SEVEN - timedelta(minutes=10))
    await keeper.tick()
    failed = await _stored(session_factory)
    assert failed is not None
    assert failed.state is WakeTimerState.FAILED


async def test_a_lock_that_fails_is_tried_again(
    keeper: WakeKeeper, lock: _Lock, now: _Clock, session_factory: SessionFactory
) -> None:
    now.now = _SEVEN
    await _add_run(session_factory, status=RunStatus.RINGING.value, ring_at=_SEVEN)
    lock.error = OSError("고장")

    await keeper.tick()
    assert keeper.level is AwakeLevel.NONE

    lock.error = None
    await keeper.tick()
    assert lock.levels == [AwakeLevel.DISPLAY]


async def test_the_lock_is_released_when_the_scheduler_stops(
    keeper: WakeKeeper, timer: _Timer, lock: _Lock, now: _Clock, session_factory: SessionFactory
) -> None:
    await _add(session_factory)
    now.now = _SEVEN - timedelta(seconds=30)
    stop_event = asyncio.Event()

    task = asyncio.create_task(keeper.run(stop_event))
    async with asyncio.timeout(2):
        while keeper.level is AwakeLevel.NONE:
            await asyncio.sleep(0.01)
    stop_event.set()
    await task

    # 붙들기는 놓고, 깨우기 타이머는 거두지 않습니다.
    assert lock.levels == [AwakeLevel.SYSTEM, AwakeLevel.NONE]
    assert None not in timer.calls[1:]
