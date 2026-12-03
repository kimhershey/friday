"""
@file test_alarm_ringer.py
@description 알람 울리기(SCH-TIME-02)가 시각이 된 알람을 울리고, 대답과 시간에 따라 그치거나 다시 울리는지 실제 PostgreSQL로 확인합니다(SC-02).
@module scheduler.tests.test_alarm_ringer
"""

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.timing.ringer import AlarmRinger
from shared.config.settings import AlarmSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus
from shared.protocol.alarm_link import RingingAlarm

pytestmark = pytest.mark.db

_SEVEN = datetime(2026, 12, 3, 22, 0, tzinfo=UTC)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class _Bell:
    """받은 목록을 차례대로 적어 두는 시험용 알람."""

    def __init__(self) -> None:
        self.shown: list[tuple[str, ...]] = []

    async def show(self, alarms: Sequence[RingingAlarm]) -> None:
        self.shown.append(tuple(alarm.title for alarm in alarms))


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    yield factory
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))


@pytest.fixture
def now() -> _Clock:
    return _Clock(_SEVEN)


@pytest.fixture
def bell() -> _Bell:
    return _Bell()


@pytest.fixture
def ringer(session_factory: SessionFactory, bell: _Bell, now: _Clock) -> AlarmRinger:
    return AlarmRinger(
        session_factory=session_factory,
        bell=bell,
        settings=AlarmSettings(max_ring_seconds=600, _env_file=None),
        tick_seconds=0.01,
        now=now,
    )


async def _add(factory: SessionFactory, **values: Any) -> uuid.UUID:
    """시각이 된 알람의 수행 기록 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
        "expected_at": _SEVEN,
        "status": RunStatus.PENDING.value,
    }
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).add_run(ScheduleRunRow(**{**defaults, **values}))
        return run.id


async def _get(factory: SessionFactory, run_id: uuid.UUID) -> ScheduleRunRow:
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).get_run(run_id)
        assert run is not None
        return run


async def _set(factory: SessionFactory, run_id: uuid.UUID, **values: Any) -> None:
    """백엔드가 대답을 듣고 기록을 고친 것처럼 값을 바꿉니다."""
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).get_run(run_id)
        assert run is not None
        for name, value in values.items():
            setattr(run, name, value)


async def test_a_due_alarm_starts_ringing(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory)

    alarms = await ringer.tick()

    run = await _get(session_factory, run_id)
    assert (run.status, run.ring_at) == (RunStatus.RINGING.value, _SEVEN)
    assert alarms == (RingingAlarm(run_id=str(run_id), title="기상", ringing_since=_SEVEN),)
    assert bell.shown == [("기상",)]


async def test_the_bell_is_told_only_when_the_list_changes(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory, now: _Clock
) -> None:
    await ringer.tick()
    await _add(session_factory)
    await ringer.tick()
    now.now += timedelta(seconds=30)
    await ringer.tick()
    await ringer.tick()

    # 처음에는 빈 목록을 한 번 알려, 호스트 에이전트가 울리던 것을 그치게 합니다.
    assert bell.shown == [(), ("기상",)]


async def test_an_answered_alarm_stops(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory, now: _Clock
) -> None:
    run_id = await _add(session_factory)
    await ringer.tick()

    await _set(session_factory, run_id, status=RunStatus.DISMISSED.value, finished_at=now.now)
    alarms = await ringer.tick()

    assert alarms == ()
    assert bell.shown == [("기상",), ()]
    assert (await _get(session_factory, run_id)).status == RunStatus.DISMISSED.value


async def test_a_snoozed_alarm_rings_again_when_its_time_comes(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory, now: _Clock
) -> None:
    run_id = await _add(session_factory)
    await ringer.tick()
    again_at = _SEVEN + timedelta(minutes=5)
    await _set(
        session_factory, run_id, status=RunStatus.SNOOZED.value, ring_at=again_at, snooze_count=1
    )

    now.now = again_at - timedelta(seconds=1)
    waiting = await ringer.tick()
    now.now = again_at
    [ringing] = await ringer.tick()

    assert waiting == ()
    assert ringing.ringing_since == again_at
    assert bell.shown == [("기상",), (), ("기상",)]
    run = await _get(session_factory, run_id)
    assert (run.status, run.snooze_count) == (RunStatus.RINGING.value, 1)


async def test_an_alarm_nobody_answers_stops_after_the_limit(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory, now: _Clock
) -> None:
    run_id = await _add(session_factory)
    await ringer.tick()

    now.now = _SEVEN + timedelta(seconds=600)
    still = await ringer.tick()
    now.now = _SEVEN + timedelta(seconds=601)
    stopped = await ringer.tick()

    assert (len(still), stopped) == (1, ())
    run = await _get(session_factory, run_id)
    assert (run.status, run.finished_at) == (RunStatus.UNANSWERED.value, now.now)
    assert bell.shown == [("기상",), ()]


async def test_several_alarms_ring_in_the_order_they_started(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory, title="첫째")
    await ringer.tick()
    now.now += timedelta(minutes=1)
    await _add(session_factory, title="둘째")
    await ringer.tick()

    assert bell.shown == [("첫째",), ("첫째", "둘째")]


async def test_other_kinds_are_left_alone(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory
) -> None:
    command = await _add(session_factory, kind="command", title="뉴스", command="요약해 줘")
    missed = await _add(session_factory, status=RunStatus.MISSED.value)

    assert await ringer.tick() == ()
    for run_id, status in ((command, RunStatus.PENDING), (missed, RunStatus.MISSED)):
        assert (await _get(session_factory, run_id)).status == status.value


async def test_a_due_reminder_goes_out_without_the_bell(
    ringer: AlarmRinger, bell: _Bell, session_factory: SessionFactory
) -> None:
    """알림은 울리는 중으로 넘기되, 소리를 되풀이하지 않으므로 호스트 에이전트에는 알리지 않습니다."""
    run_id = await _add(session_factory, kind="reminder", title="회의")

    assert await ringer.tick() == ()

    run = await _get(session_factory, run_id)
    assert run.status == RunStatus.RINGING.value
    assert run.ring_at == _SEVEN
    assert bell.shown == [()]


async def test_a_snoozed_reminder_goes_out_again(
    ringer: AlarmRinger, now: _Clock, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, kind="reminder", title="회의")
    await ringer.tick()
    again = _SEVEN + timedelta(minutes=5)
    await _set(session_factory, run_id, status=RunStatus.SNOOZED.value, ring_at=again)

    now.now = again - timedelta(seconds=1)
    await ringer.tick()
    assert (await _get(session_factory, run_id)).status == RunStatus.SNOOZED.value

    now.now = again
    await ringer.tick()
    run = await _get(session_factory, run_id)
    assert run.status == RunStatus.RINGING.value
    assert run.ring_at == again


async def test_a_reminder_nobody_answers_counts_as_told(
    ringer: AlarmRinger, now: _Clock, session_factory: SessionFactory
) -> None:
    """알림은 알린 것으로 치고 화면에서 거둡니다. 알람처럼 대답 없음으로 남기지 않습니다."""
    run_id = await _add(session_factory, kind="reminder", title="회의")
    await ringer.tick()

    now.now = _SEVEN + timedelta(seconds=601)
    await ringer.tick()

    run = await _get(session_factory, run_id)
    assert run.status == RunStatus.NOTIFIED.value
    assert run.finished_at == now.now


async def test_a_restarted_ringer_tells_the_bell_what_is_still_ringing(
    ringer: AlarmRinger, session_factory: SessionFactory, now: _Clock
) -> None:
    await _add(session_factory)
    await ringer.tick()

    # 작업 실행기가 다시 떠도 울리던 알람은 처음 울리기 시작한 시각 그대로 이어집니다.
    now.now += timedelta(minutes=2)
    fresh_bell = _Bell()
    restarted = AlarmRinger(
        session_factory=session_factory,
        bell=fresh_bell,
        settings=AlarmSettings(max_ring_seconds=600, _env_file=None),
        tick_seconds=0.01,
        now=now,
    )
    [alarm] = await restarted.tick()

    assert alarm.ringing_since == _SEVEN
    assert fresh_bell.shown == [("기상",)]
