"""
@file test_schedules.py
@description 예약이 다음에 돌아오는 시각의 계산과, 때의 모양을 확인합니다(SC-03, SC-06).
@module shared.tests.test_schedules
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from shared.domain.schedules import (
    FINISHED_RUN_STATUSES,
    DueDecision,
    InvalidScheduleTimeError,
    MissedPolicy,
    Repeat,
    RunStatus,
    ScheduleTime,
    decide_due,
    is_missed,
    next_occurrence,
)

_SEOUL = ZoneInfo("Asia/Seoul")
_NEW_YORK = ZoneInfo("America/New_York")
# 2026년 12월 3일 목요일 오후 2시 30분.
_NOW = datetime(2026, 12, 3, 14, 30, tzinfo=_SEOUL)


def _at(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=_SEOUL)


def test_a_one_time_schedule_comes_once_and_never_after() -> None:
    spec = ScheduleTime(repeat=Repeat.ONCE, at=time(16), on=date(2026, 12, 3))

    assert next_occurrence(spec, _NOW, _SEOUL) == _at(12, 3, 16)
    assert next_occurrence(spec, _at(12, 3, 16), _SEOUL) is None
    assert next_occurrence(spec, _at(12, 4, 9), _SEOUL) is None


def test_a_daily_schedule_comes_today_if_the_time_is_ahead_or_else_tomorrow() -> None:
    assert next_occurrence(ScheduleTime(Repeat.DAILY, time(22)), _NOW, _SEOUL) == _at(12, 3, 22)
    assert next_occurrence(ScheduleTime(Repeat.DAILY, time(7)), _NOW, _SEOUL) == _at(12, 4, 7)
    # 바로 그 시각에는 다음 날의 것을 냅니다. 같은 것을 두 번 울리지 않습니다.
    at_the_moment = ScheduleTime(Repeat.DAILY, time(14, 30))
    assert next_occurrence(at_the_moment, _NOW, _SEOUL) == _at(12, 4, 14, 30)


def test_a_weekday_schedule_skips_the_weekend() -> None:
    spec = ScheduleTime(Repeat.WEEKDAYS, time(7))

    assert next_occurrence(spec, _NOW, _SEOUL) == _at(12, 4, 7)
    # 금요일 아침이 지나면 다음은 월요일입니다.
    assert next_occurrence(spec, _at(12, 4, 7), _SEOUL) == _at(12, 7, 7)


def test_a_weekly_schedule_comes_on_its_days() -> None:
    spec = ScheduleTime(Repeat.WEEKLY, time(9), weekdays=(0, 3))

    # 목요일 오전 9시는 지났으므로 다음 월요일, 그다음은 목요일입니다.
    assert next_occurrence(spec, _NOW, _SEOUL) == _at(12, 7, 9)
    assert next_occurrence(spec, _at(12, 7, 9), _SEOUL) == _at(12, 10, 9)
    # 하루뿐인 요일이 오늘이고 시각이 지났으면 이레 뒤입니다.
    thursday = ScheduleTime(Repeat.WEEKLY, time(9), weekdays=(3,))
    assert next_occurrence(thursday, _NOW, _SEOUL) == _at(12, 10, 9)


def test_times_follow_the_users_time_zone() -> None:
    spec = ScheduleTime(Repeat.DAILY, time(7))
    # 서울의 오후 2시 30분은 뉴욕의 같은 날 0시 30분입니다.
    found = next_occurrence(spec, _NOW, _NEW_YORK)

    assert found == datetime(2026, 12, 3, 7, tzinfo=_NEW_YORK)


def test_the_clock_change_keeps_the_local_time() -> None:
    spec = ScheduleTime(Repeat.DAILY, time(7))
    # 2026년 11월 1일 뉴욕은 여름 시간이 끝납니다. 전날과 다음 날 모두 그곳의 7시입니다.
    before = datetime(2026, 10, 31, 12, tzinfo=_NEW_YORK)

    first = next_occurrence(spec, before, _NEW_YORK)
    assert first == datetime(2026, 11, 1, 7, tzinfo=_NEW_YORK)
    assert first is not None
    # 같은 시간대끼리의 뺄셈은 벽시계의 차이만 세므로 UTC로 바꿔 실제 간격을 잽니다.
    previous = datetime(2026, 10, 31, 7, tzinfo=_NEW_YORK)
    assert first.astimezone(UTC) - previous.astimezone(UTC) == timedelta(hours=25)


@pytest.mark.parametrize(
    "build",
    [
        lambda: ScheduleTime(Repeat.ONCE, time(7)),
        lambda: ScheduleTime(Repeat.DAILY, time(7), on=date(2026, 12, 4)),
        lambda: ScheduleTime(Repeat.WEEKLY, time(7)),
        lambda: ScheduleTime(Repeat.DAILY, time(7), weekdays=(0,)),
        lambda: ScheduleTime(Repeat.WEEKLY, time(7), weekdays=(7,)),
        lambda: ScheduleTime(Repeat.WEEKLY, time(7), weekdays=(2, 0)),
        lambda: ScheduleTime(Repeat.WEEKLY, time(7), weekdays=(1, 1)),
        lambda: ScheduleTime(Repeat.DAILY, time(7, tzinfo=_SEOUL)),
    ],
)
def test_a_time_whose_parts_disagree_is_refused(build: object) -> None:
    assert callable(build)
    with pytest.raises(InvalidScheduleTimeError):
        build()


def test_being_a_little_late_is_not_missing_it() -> None:
    expected = _at(12, 3, 7)
    grace = timedelta(minutes=2)

    assert not is_missed(expected, expected + timedelta(seconds=90), grace=grace)
    assert is_missed(expected, expected + timedelta(minutes=3), grace=grace)
    assert not is_missed(expected, expected - timedelta(hours=1), grace=grace)


# ── 시각이 된 예약의 판정 (SC-06) ─────────────────────────────────

_GRACE = timedelta(minutes=5)
_DAILY_7 = ScheduleTime(Repeat.DAILY, time(7))


def test_a_schedule_on_time_is_performed_and_comes_again_tomorrow() -> None:
    expected = _at(12, 4, 7)

    decision = decide_due(
        _DAILY_7,
        MissedPolicy.SKIP,
        expected=expected,
        now=expected + timedelta(seconds=2),
        zone=_SEOUL,
        grace=_GRACE,
    )

    assert decision == DueDecision(
        status=RunStatus.PENDING, was_missed=False, next_run_at=_at(12, 5, 7)
    )


@pytest.mark.parametrize(
    ("policy", "status"),
    [(MissedPolicy.SKIP, RunStatus.MISSED), (MissedPolicy.RUN, RunStatus.PENDING)],
)
def test_a_missed_schedule_follows_its_policy(policy: MissedPolicy, status: RunStatus) -> None:
    # 이틀 뒤 낮에 켜졌습니다. 그 사이의 것은 한 번으로 치고, 다음은 지금보다 뒤의 것입니다.
    decision = decide_due(
        _DAILY_7,
        policy,
        expected=_at(12, 4, 7),
        now=_at(12, 6, 12),
        zone=_SEOUL,
        grace=_GRACE,
    )

    assert decision == DueDecision(status=status, was_missed=True, next_run_at=_at(12, 7, 7))


def test_a_one_time_schedule_does_not_come_again() -> None:
    spec = ScheduleTime(Repeat.ONCE, time(7), on=date(2026, 12, 4))

    decision = decide_due(
        spec,
        MissedPolicy.SKIP,
        expected=_at(12, 4, 7),
        now=_at(12, 4, 7),
        zone=_SEOUL,
        grace=_GRACE,
    )

    assert (decision.status, decision.next_run_at) == (RunStatus.PENDING, None)


def test_every_run_status_is_either_finished_or_still_going() -> None:
    going = set(RunStatus) - FINISHED_RUN_STATUSES

    assert going == {RunStatus.PENDING, RunStatus.RINGING, RunStatus.SNOOZED, RunStatus.RUNNING}
