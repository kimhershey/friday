"""
@file schedules.py
@description 도메인 값과 계산 — 예약의 종류, 반복, 다음에 돌아오는 시각의 계산입니다(SC-01, SC-03, SC-06).
@module shared.domain.schedules

시각은 사용자가 있는 곳의 시간대로 다룹니다. 시간대는 부르는 쪽이 환경변수에서 읽어 넘깁니다.
한국어 시간 표현을 읽는 일은 schedule_phrases가 맡습니다.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

# 요일의 번호. 월요일이 0입니다(datetime.weekday와 같습니다).
MONDAY = 0
FRIDAY = 4
SATURDAY = 5
SUNDAY = 6
WORKDAYS: tuple[int, ...] = (0, 1, 2, 3, 4)
WEEKEND: tuple[int, ...] = (SATURDAY, SUNDAY)

_DAYS_IN_WEEK = 7

# 둘 수 있는 예약의 최대 건수.
MAX_SCHEDULES = 200
# 예약의 이름과, 명령 예약이 시킬 일의 최대 글자 수.
MAX_SCHEDULE_TITLE_CHARACTERS = 100
MAX_SCHEDULE_COMMAND_CHARACTERS = 1000
# 사람이 없을 때 써도 되는 도구의 가장 높은 등급. 3등급 이상은 고를 수 없습니다(시안 WSched).
MAX_UNATTENDED_GRADE = 2


class ScheduleKind(StrEnum):
    """
    예약의 종류.

    ALARM은 대답할 때까지 울리는 알람과 타이머, REMINDER는 할 일을 한 번 알리는 알림,
    COMMAND는 사람이 없어도 수행하는 명령 예약, POWER는 미뤄 둔 전원 동작입니다.
    """

    ALARM = "alarm"
    REMINDER = "reminder"
    COMMAND = "command"
    POWER = "power"


class Repeat(StrEnum):
    """예약이 되풀이되는 방식. 시안 WSched의 한 번, 매일, 평일, 매주입니다."""

    ONCE = "once"
    DAILY = "daily"
    WEEKDAYS = "weekdays"
    WEEKLY = "weekly"


class MissedPolicy(StrEnum):
    """PC가 꺼져 있어 놓친 예약을 다음에 켜졌을 때 어떻게 할지(SC-06)."""

    SKIP = "skip"
    RUN = "run"


class RunStatus(StrEnum):
    """
    예약이 한 번 돌아온 것(수행 기록)의 상태.

    PENDING은 시각이 되어 울리거나 수행하기를 기다리는 중입니다. 알람은 RINGING(울리는 중)과
    SNOOZED(조금 뒤에 다시 울림)를 오가다 DISMISSED(대답함)나 UNANSWERED(대답 없이 그침)로 끝납니다.
    알림은 NOTIFIED, 명령 예약과 전원 예약은 RUNNING을 거쳐 SUCCEEDED나 FAILED로 끝납니다.
    MISSED는 PC가 꺼져 있어 놓치고 건너뛴 것, CANCELLED는 사용자가 그만두게 한 것입니다.
    """

    PENDING = "pending"
    RINGING = "ringing"
    SNOOZED = "snoozed"
    DISMISSED = "dismissed"
    UNANSWERED = "unanswered"
    NOTIFIED = "notified"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    MISSED = "missed"
    CANCELLED = "cancelled"


# 더 할 일이 없는 상태.
FINISHED_RUN_STATUSES: frozenset[RunStatus] = frozenset(
    {
        RunStatus.DISMISSED,
        RunStatus.UNANSWERED,
        RunStatus.NOTIFIED,
        RunStatus.SUCCEEDED,
        RunStatus.FAILED,
        RunStatus.MISSED,
        RunStatus.CANCELLED,
    }
)


class InvalidScheduleTimeError(ValueError):
    """반복 방식과 날짜, 요일이 서로 맞지 않을 때."""


@dataclass(frozen=True)
class ScheduleTime:
    """
    예약이 돌아오는 때.

    @param repeat: 되풀이되는 방식
    @param at: 사용자가 있는 곳의 시각
    @param on: 한 번만 하는 예약의 날짜. 되풀이되는 예약에는 없습니다.
    @param weekdays: 매주 하는 예약의 요일(월요일이 0). 작은 것부터 겹치지 않게 둡니다.
    """

    repeat: Repeat
    at: time
    on: date | None = None
    weekdays: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.at.tzinfo is not None:
            raise InvalidScheduleTimeError("시각에는 시간대를 붙이지 않습니다.")
        is_once = self.repeat is Repeat.ONCE
        if is_once != (self.on is not None):
            raise InvalidScheduleTimeError("날짜는 한 번만 하는 예약에만 적습니다.")
        is_weekly = self.repeat is Repeat.WEEKLY
        if is_weekly != bool(self.weekdays):
            raise InvalidScheduleTimeError("요일은 매주 하는 예약에만 적습니다.")
        is_sorted = list(self.weekdays) == sorted(set(self.weekdays))
        is_in_range = all(MONDAY <= day <= SUNDAY for day in self.weekdays)
        if not (is_sorted and is_in_range):
            raise InvalidScheduleTimeError("요일은 0(월)부터 6(일)까지 겹치지 않게 적습니다.")


def local_datetime(day: date, at: time, zone: ZoneInfo) -> datetime:
    """
    날짜와 시각을 그 시간대의 시각으로 만듭니다.

    @param day: 날짜
    @param at: 시간대가 없는 시각
    @param zone: 사용자가 있는 곳의 시간대
    @returns: 시간대가 붙은 시각
    """
    return datetime.combine(day, at, tzinfo=zone)


def _repeat_days(spec: ScheduleTime) -> tuple[int, ...]:
    """되풀이되는 예약이 돌아오는 요일."""
    if spec.repeat is Repeat.DAILY:
        return (*WORKDAYS, *WEEKEND)
    if spec.repeat is Repeat.WEEKDAYS:
        return WORKDAYS
    return spec.weekdays


def next_occurrence(spec: ScheduleTime, after: datetime, zone: ZoneInfo) -> datetime | None:
    """
    예약이 `after`보다 뒤에 처음 돌아오는 시각을 셉니다.

    @param spec: 예약이 돌아오는 때
    @param after: 이 시각보다 뒤의 것을 찾습니다(시간대가 붙은 시각).
    @param zone: 사용자가 있는 곳의 시간대
    @returns: 다음 시각. 한 번만 하는 예약이 이미 지났으면 None
    """
    # 한 번만 하는 예약: 그 날짜의 시각이 아직 오지 않았을 때만 돌아옵니다.
    if spec.repeat is Repeat.ONCE:
        assert spec.on is not None  # noqa: S101
        moment = local_datetime(spec.on, spec.at, zone)
        return moment if moment > after else None

    # 되풀이되는 예약: 오늘부터 이레 뒤까지 맞는 요일을 찾습니다. 이레 뒤는 오늘의 시각이 지났을 때 씁니다.
    days = _repeat_days(spec)
    today = after.astimezone(zone).date()
    for offset in range(_DAYS_IN_WEEK + 1):
        day = today + timedelta(days=offset)
        if day.weekday() not in days:
            continue
        moment = local_datetime(day, spec.at, zone)
        if moment > after:
            return moment
    return None


def is_missed(expected: datetime, now: datetime, *, grace: timedelta) -> bool:
    """
    돌아올 시각을 놓쳤는지 봅니다. 조금 늦은 것(작업 실행기가 도는 틈)은 놓친 것으로 치지 않습니다.

    @param expected: 돌아올 예정이던 시각
    @param now: 지금 시각
    @param grace: 이만큼까지 늦은 것은 제때로 칩니다.
    @returns: 놓쳤으면 True
    """
    return now - expected > grace


@dataclass(frozen=True)
class DueDecision:
    """
    시각이 된 예약 하나를 어떻게 할지.

    @param status: 수행 기록의 첫 상태. PENDING이면 울리거나 수행하고, MISSED면 건너뜁니다.
    @param was_missed: 제때를 놓쳤는지(늦게라도 수행하는 것을 포함)
    @param next_run_at: 그다음에 돌아오는 시각. 다시 오지 않으면 None
    """

    status: RunStatus
    was_missed: bool
    next_run_at: datetime | None


def decide_due(
    spec: ScheduleTime,
    policy: MissedPolicy,
    *,
    expected: datetime,
    now: datetime,
    zone: ZoneInfo,
    grace: timedelta,
) -> DueDecision:
    """
    시각이 된 예약을 수행할지 건너뛸지와, 그다음에 돌아오는 시각을 정합니다(SC-06).

    PC가 꺼져 있던 동안 여러 번 지나갔어도 한 번으로 칩니다. 다음 시각은 지금보다 뒤의 것입니다.

    @param spec: 예약이 돌아오는 때
    @param policy: 놓쳤을 때의 처리
    @param expected: 돌아올 예정이던 시각
    @param now: 지금 시각
    @param zone: 사용자가 있는 곳의 시간대
    @param grace: 이만큼까지 늦은 것은 제때로 칩니다.
    @returns: 수행 기록의 첫 상태와 다음 시각
    """
    was_missed = is_missed(expected, now, grace=grace)
    should_skip = was_missed and policy is MissedPolicy.SKIP
    status = RunStatus.MISSED if should_skip else RunStatus.PENDING
    return DueDecision(
        status=status, was_missed=was_missed, next_run_at=next_occurrence(spec, now, zone)
    )
