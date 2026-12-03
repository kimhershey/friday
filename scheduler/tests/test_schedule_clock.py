"""
@file test_schedule_clock.py
@description 예약 시계(SCH-TIME-01)가 시각이 된 예약의 수행 기록을 만들고 다음 시각을 적는지 실제 PostgreSQL로 확인합니다(SC-06, SC-07).
@module scheduler.tests.test_schedule_clock
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.timing.clock import ScheduleClock
from shared.config.settings import ScheduleClockSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.domain.schedules import RunStatus

pytestmark = pytest.mark.db

# 서울의 2026년 12월 4일 금요일 오전 7시.
_SEVEN = datetime(2026, 12, 3, 22, 0, tzinfo=UTC)


class _Clock:
    """테스트가 돌리는 시계."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


async def _clear(factory: SessionFactory) -> None:
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
        await session.execute(delete(ScheduleRow))


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    await _clear(factory)
    yield factory
    await _clear(factory)


@pytest.fixture
def now() -> _Clock:
    return _Clock(_SEVEN)


@pytest.fixture
def clock(session_factory: SessionFactory, now: _Clock) -> ScheduleClock:
    return ScheduleClock(
        session_factory=session_factory,
        timezone="Asia/Seoul",
        settings=ScheduleClockSettings(tick_seconds=0.01, grace_seconds=300, _env_file=None),
        now=now,
    )


async def _add(factory: SessionFactory, **values: Any) -> ScheduleRow:
    """매일 오전 7시에 울리는 알람을 바탕으로 예약 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
        "repeat": "daily",
        "at_time": time(7),
        "weekdays": [],
        "next_run_at": _SEVEN,
    }
    async with session_scope(factory) as session:
        return await SchedulesRepository(session).add(ScheduleRow(**{**defaults, **values}))


async def _schedules(factory: SessionFactory) -> list[ScheduleRow]:
    async with session_scope(factory) as session:
        return list(await SchedulesRepository(session).list_rows())


async def _runs(factory: SessionFactory) -> list[ScheduleRunRow]:
    async with session_scope(factory) as session:
        return list(await SchedulesRepository(session).list_runs())


async def test_a_due_alarm_gets_a_run_and_its_next_time(
    clock: ScheduleClock, session_factory: SessionFactory
) -> None:
    schedule = await _add(session_factory)

    created = await clock.tick()

    [run] = await _runs(session_factory)
    assert created == [run.id]
    assert (run.schedule_id, run.kind, run.title) == (schedule.id, "alarm", "기상")
    assert (run.status, run.was_missed, run.finished_at) == (RunStatus.PENDING.value, False, None)
    assert run.expected_at == _SEVEN
    [kept] = await _schedules(session_factory)
    assert kept.next_run_at == _SEVEN + timedelta(days=1)
    assert kept.last_run_at == _SEVEN


async def test_nothing_happens_before_the_time_and_nothing_twice_after(
    clock: ScheduleClock, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory)

    now.now = _SEVEN - timedelta(seconds=1)
    early = await clock.tick()
    now.now = _SEVEN
    on_time = await clock.tick()
    again = await clock.tick()

    assert (early, len(on_time), again) == ([], 1, [])
    assert len(await _runs(session_factory)) == 1


async def test_a_one_time_schedule_is_removed_after_it_comes_and_the_run_keeps_what_it_was(
    clock: ScheduleClock, session_factory: SessionFactory
) -> None:
    await _add(
        session_factory,
        kind="command",
        title="뉴스",
        command="오늘의 뉴스를 요약해 줘",
        repeat="once",
        on_date=date(2026, 12, 4),
        unattended_grade=1,
        shuts_down_after=True,
    )

    await clock.tick()

    assert await _schedules(session_factory) == []
    [run] = await _runs(session_factory)
    assert run.schedule_id is None
    assert (run.kind, run.title, run.command) == ("command", "뉴스", "오늘의 뉴스를 요약해 줘")
    assert (run.unattended_grade, run.shuts_down_after) == (1, True)
    assert run.status == RunStatus.PENDING.value


async def test_a_little_late_is_still_on_time(
    clock: ScheduleClock, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory)
    now.now = _SEVEN + timedelta(minutes=4)

    await clock.tick()

    [run] = await _runs(session_factory)
    assert (run.status, run.was_missed) == (RunStatus.PENDING.value, False)


async def test_a_missed_schedule_is_skipped_by_default_and_counted_once(
    clock: ScheduleClock, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory)
    # PC가 사흘 꺼져 있다가 낮 12시에 켜졌습니다.
    now.now = _SEVEN + timedelta(days=3, hours=5)

    await clock.tick()
    await clock.tick()

    [run] = await _runs(session_factory)
    assert (run.status, run.was_missed) == (RunStatus.MISSED.value, True)
    assert run.expected_at == _SEVEN
    assert run.finished_at == now.now
    assert run.reported_at is None
    [kept] = await _schedules(session_factory)
    assert kept.next_run_at == _SEVEN + timedelta(days=4)


async def test_a_missed_schedule_runs_when_the_pc_is_back_if_told_to(
    clock: ScheduleClock, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory, kind="command", command="백업해 줘", missed_policy="run")
    now.now = _SEVEN + timedelta(hours=2)

    await clock.tick()

    [run] = await _runs(session_factory)
    assert (run.status, run.was_missed, run.finished_at) == (RunStatus.PENDING.value, True, None)


async def test_a_missed_one_time_schedule_is_recorded_and_removed(
    clock: ScheduleClock, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory, repeat="once", on_date=date(2026, 12, 4))
    now.now = _SEVEN + timedelta(hours=1)

    await clock.tick()

    assert await _schedules(session_factory) == []
    [run] = await _runs(session_factory)
    assert (run.status, run.title) == (RunStatus.MISSED.value, "기상")


async def test_schedules_that_are_off_or_not_due_are_left_alone(
    clock: ScheduleClock, session_factory: SessionFactory
) -> None:
    await _add(session_factory, title="꺼짐", is_enabled=False, next_run_at=None)
    await _add(session_factory, title="저녁", next_run_at=_SEVEN + timedelta(hours=12))

    assert await clock.tick() == []
    assert await _runs(session_factory) == []


async def test_due_schedules_come_in_order_and_in_batches(
    session_factory: SessionFactory, now: _Clock
) -> None:
    clock = ScheduleClock(
        session_factory=session_factory,
        timezone="Asia/Seoul",
        settings=ScheduleClockSettings(batch_size=2, _env_file=None),
        now=now,
    )
    for minutes, title in ((2, "셋째"), (0, "첫째"), (1, "둘째")):
        await _add(session_factory, title=title, next_run_at=_SEVEN + timedelta(minutes=minutes))
    now.now = _SEVEN + timedelta(minutes=3)

    first = await clock.tick()
    second = await clock.tick()

    assert (len(first), len(second)) == (2, 1)
    assert [run.title for run in await _runs(session_factory)] == ["첫째", "둘째", "셋째"]


async def test_two_clocks_do_not_fire_the_same_schedule_twice(
    clock: ScheduleClock, session_factory: SessionFactory
) -> None:
    await _add(session_factory)

    results = await asyncio.gather(clock.tick(), clock.tick(), clock.tick())

    assert sorted(len(created) for created in results) == [0, 0, 1]
    assert len(await _runs(session_factory)) == 1


async def test_the_clock_keeps_looking_until_told_to_stop(
    clock: ScheduleClock, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory, next_run_at=_SEVEN + timedelta(seconds=30))
    stop_event = asyncio.Event()
    running = asyncio.create_task(clock.run(stop_event))

    # 시각이 되기 전에는 기록이 없고, 시각이 되면 다음 살핌에서 생깁니다.
    await asyncio.sleep(0.05)
    assert await _runs(session_factory) == []
    now.now = _SEVEN + timedelta(seconds=30)
    async with asyncio.timeout(5):
        while not await _runs(session_factory):
            await asyncio.sleep(0.01)
    stop_event.set()
    await running

    assert len(await _runs(session_factory)) == 1
