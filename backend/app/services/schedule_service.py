"""
@file schedule_service.py
@description service 계층(SVC-SCHD-02) — 알람, 알림, 명령 예약, 전원 예약을 만들고 보고 고치고 지웁니다(SC-01, SC-03, SC-04, SC-07, PW-01).
@module backend.app.services.schedule_service

예약을 고칠 때마다 다음에 돌아오는 시각을 다시 셈해 함께 적습니다. 시각이 되었을 때 울리고 수행하는 일은
작업 실행기가 그 값을 읽어 맡습니다. 화면(예약 창)과 음성(예약 도구)이 같은 서비스를 씁니다.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.schedules import (
    ScheduleCreateBody,
    ScheduleLastRun,
    ScheduleList,
    ScheduleRunStarted,
    ScheduleUpdateBody,
    ScheduleView,
    ScheduleWhen,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.domain.schedules import (
    MAX_SCHEDULES,
    MissedPolicy,
    Repeat,
    RunStatus,
    ScheduleKind,
    ScheduleTime,
    next_occurrence,
)
from shared.domain.wake_status import WAKE_STATUS_SETTING_KEY, parse_wake_status
from shared.protocol.host_control import PowerAction

# 전원 예약이 시킬 일의 자리에 적어 두는 전원 동작의 부호.
_POWER_ACTIONS = frozenset(action.value for action in PowerAction)


@dataclass(frozen=True)
class WakingSchedule:
    """
    PC를 깨워서 하기로 한 예약 하나.

    @param title: 예약의 이름
    @param at: 돌아오는 시각(사용자의 시간대)
    """

    title: str
    at: datetime


def _time_of(row: ScheduleRow) -> ScheduleTime:
    """테이블의 줄에서 예약이 돌아오는 때를 읽습니다."""
    return ScheduleTime(
        repeat=Repeat(row.repeat),
        at=row.at_time,
        on=row.on_date,
        weekdays=tuple(row.weekdays),
    )


def _last_run_view(run: ScheduleRunRow | None) -> ScheduleLastRun | None:
    """마지막 수행 기록을 화면용으로 줄입니다."""
    if run is None:
        return None
    return ScheduleLastRun(
        status=RunStatus(run.status),
        was_missed=run.was_missed,
        expected_at=run.expected_at,
        finished_at=run.finished_at,
        result_summary=run.result_summary,
    )


def _view(row: ScheduleRow, last_run: ScheduleRunRow | None = None) -> ScheduleView:
    """테이블의 줄을 화면용으로 바꿉니다. 마지막 수행 기록을 넘기면 함께 싣습니다."""
    return ScheduleView(
        id=row.id,
        kind=ScheduleKind(row.kind),
        title=row.title,
        command=row.command,
        when=ScheduleWhen.from_domain(_time_of(row)),
        is_enabled=row.is_enabled,
        wakes_pc=row.wakes_pc,
        shuts_down_after=row.shuts_down_after,
        missed_policy=MissedPolicy(row.missed_policy),
        unattended_grade=row.unattended_grade,
        next_run_at=row.next_run_at,
        last_run_at=row.last_run_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        last_run=_last_run_view(last_run),
    )


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "schedule_not_found", "예약이 없습니다")


def _invalid(message: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "schedule_invalid", message)


def _time_passed() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "schedule_time_passed", "이미 지난 시각입니다"
    )


def _not_runnable() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "schedule_not_runnable",
        "명령 예약만 지금 실행할 수 있습니다",
    )


def _already_waiting() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "schedule_already_waiting",
        "이 예약은 이미 수행을 기다리거나 수행하고 있습니다",
    )


def _limit_reached() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT, "schedule_limit_reached", "예약을 더 만들 수 없습니다"
    )


def _check_command_fields(row: ScheduleRow) -> None:
    """
    명령 예약과 전원 예약에만 있는 값이 종류와 맞는지 봅니다.

    @raises ApiError 명령 예약에 시킬 일이 없거나, 전원 예약의 동작이 틀렸거나,
        다른 종류에 명령 예약의 값이 있을 때(422)
    """
    is_command = row.kind == ScheduleKind.COMMAND.value
    if is_command and not row.command:
        raise _invalid("명령 예약에는 시킬 일을 적어야 합니다")
    if is_command:
        return
    has_command_options = row.shuts_down_after or row.unattended_grade != 0
    if has_command_options:
        raise _invalid("끝나면 끄기와 도구의 등급은 명령 예약에만 적습니다")

    # 전원 예약: 시킬 일의 자리에 전원 동작의 부호를 적어 둡니다. 다른 글로는 바꿀 수 없습니다.
    if row.kind == ScheduleKind.POWER.value:
        if row.command not in _POWER_ACTIONS:
            raise _invalid("전원 예약의 동작은 바꿀 수 없습니다")
        return
    if row.command is not None:
        raise _invalid("시킬 일은 명령 예약에만 적습니다")


class ScheduleService:
    """
    예약 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param max_count: 둘 수 있는 최대 건수
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        timezone: str,
        max_count: int = MAX_SCHEDULES,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._zone = ZoneInfo(timezone)
        self._max_count = max_count
        self._now = now

    @property
    def zone(self) -> ZoneInfo:
        """사용자의 시간대."""
        return self._zone

    def _set_next_run(self, row: ScheduleRow) -> None:
        """
        다음에 돌아오는 시각을 다시 셈해 적습니다. 꺼진 예약에는 적지 않습니다.

        @raises ApiError 켜져 있는데 다시 돌아오지 않을 때(한 번짜리의 시각이 지남, 422)
        """
        if not row.is_enabled:
            row.next_run_at = None
            return
        upcoming = next_occurrence(_time_of(row), self._now(), self._zone)
        if upcoming is None:
            raise _time_passed()
        row.next_run_at = upcoming

    async def list_schedules(self, *, kinds: Sequence[ScheduleKind] | None = None) -> ScheduleList:
        """
        예약을 먼저 돌아오는 것부터 내줍니다.

        @param kinds: 이 종류만. None이면 전부
        """
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            rows = await repository.list_rows(kinds=kinds)
            next_wake_at = await repository.next_wake_at()
            last_runs = await repository.latest_runs([row.id for row in rows])
            # 작업 실행기가 적어 둔 깨우기 타이머의 상태(SC-05). 적은 적이 없으면 모르는 것입니다.
            wake_status = parse_wake_status(
                await SettingsRepository(session).get(WAKE_STATUS_SETTING_KEY)
            )
            return ScheduleList(
                items=[_view(row, last_runs.get(row.id)) for row in rows],
                next_wake_at=next_wake_at,
                wake_timer=wake_status.state if wake_status is not None else None,
                max_count=self._max_count,
            )

    async def next_waking(self) -> WakingSchedule | None:
        """
        PC를 깨워서 하기로 한 예약 가운데 앞으로 가장 먼저 돌아오는 것을 내줍니다(PW-02).

        @returns: 그 예약의 이름과 시각. 없으면 None
        """
        async with session_scope(self._session_factory) as session:
            row = await SchedulesRepository(session).next_waking_row(after=self._now())
            if row is None or row.next_run_at is None:
                return None
            return WakingSchedule(title=row.title, at=row.next_run_at.astimezone(self._zone))

    async def get_schedule(self, schedule_id: uuid.UUID) -> ScheduleView:
        """
        예약 하나를 읽습니다.

        @raises ApiError 없는 예약일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            row = await repository.get(schedule_id)
            if row is None:
                raise _not_found()
            last_runs = await repository.latest_runs([row.id])
            return _view(row, last_runs.get(row.id))

    async def create_schedule(self, body: ScheduleCreateBody) -> ScheduleView:
        """
        예약을 만듭니다.

        @raises ApiError 종류와 값이 맞지 않거나 지난 시각일 때(422), 더 만들 수 없을 때(409)
        """
        # PC를 깨울지: 적지 않았으면 알람만 깨웁니다(SC-05).
        wakes_pc = body.wakes_pc
        if wakes_pc is None:
            wakes_pc = body.kind is ScheduleKind.ALARM
        row = ScheduleRow(
            kind=body.kind.value,
            title=body.title,
            command=body.command,
            repeat=body.when.repeat.value,
            at_time=body.when.at,
            on_date=body.when.on,
            weekdays=list(body.when.weekdays),
            is_enabled=body.is_enabled,
            wakes_pc=wakes_pc,
            shuts_down_after=body.shuts_down_after,
            missed_policy=body.missed_policy.value,
            unattended_grade=body.unattended_grade,
        )
        return await self._add(row)

    async def create_power_schedule(
        self, *, title: str, action: PowerAction, when: ScheduleTime
    ) -> ScheduleView:
        """
        미뤄 둔 전원 동작을 예약으로 만듭니다("30분 뒤에 꺼 줘", PW-01). 전원 도구만 부릅니다.

        시각을 놓치면 건너뜁니다. 뒤늦게 PC를 끄지 않기 위해서입니다.

        @param title: 화면에 보일 이름(예: "PC 종료")
        @param action: 그 시각에 할 전원 동작
        @param when: 돌아오는 때
        @raises ApiError 지난 시각일 때(422), 더 만들 수 없을 때(409)
        """
        row = ScheduleRow(
            kind=ScheduleKind.POWER.value,
            title=title,
            command=action.value,
            repeat=when.repeat.value,
            at_time=when.at,
            on_date=when.on,
            weekdays=list(when.weekdays),
            is_enabled=True,
            wakes_pc=False,
            shuts_down_after=False,
            missed_policy=MissedPolicy.SKIP.value,
            unattended_grade=0,
        )
        return await self._add(row)

    async def _add(self, row: ScheduleRow) -> ScheduleView:
        """값을 확인하고 다음 시각을 적은 뒤 예약을 넣습니다."""
        _check_command_fields(row)
        self._set_next_run(row)

        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            if await repository.count() >= self._max_count:
                raise _limit_reached()
            return _view(await repository.add(row))

    async def update_schedule(
        self, schedule_id: uuid.UUID, body: ScheduleUpdateBody
    ) -> ScheduleView:
        """
        예약에서 적은 항목만 고칩니다. 때나 켜짐을 고치면 다음에 돌아오는 시각을 다시 셈합니다.

        @raises ApiError 없는 예약일 때(404), 종류와 값이 맞지 않거나 지난 시각일 때(422)
        """
        changed = body.model_fields_set
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            row = await repository.get(schedule_id)
            if row is None:
                raise _not_found()

            # 적은 항목만 옮겨 적습니다. 시킬 일은 비울 수 있으므로 적었는지를 따로 봅니다.
            if body.title is not None:
                row.title = body.title
            if "command" in changed:
                row.command = body.command
            if body.when is not None:
                row.repeat = body.when.repeat.value
                row.at_time = body.when.at
                row.on_date = body.when.on
                row.weekdays = list(body.when.weekdays)
            if body.is_enabled is not None:
                row.is_enabled = body.is_enabled
            if body.wakes_pc is not None:
                row.wakes_pc = body.wakes_pc
            if body.shuts_down_after is not None:
                row.shuts_down_after = body.shuts_down_after
            if body.missed_policy is not None:
                row.missed_policy = body.missed_policy.value
            if body.unattended_grade is not None:
                row.unattended_grade = body.unattended_grade
            _check_command_fields(row)

            # 때나 켜짐이 바뀌었을 때만 다음 시각을 다시 셈합니다. 이름만 고칠 때는 그대로 둡니다.
            if body.when is not None or body.is_enabled is not None:
                self._set_next_run(row)
            saved = await repository.save(row)
            last_runs = await repository.latest_runs([saved.id])
            return _view(saved, last_runs.get(saved.id))

    async def run_now(self, schedule_id: uuid.UUID) -> ScheduleRunStarted:
        """
        명령 예약을 지금 한 번 수행하게 합니다(예약 창의 "지금 한 번 실행").

        수행 기록 한 줄을 넣기만 합니다. 수행은 명령 예약을 수행하는 서비스가 차례대로 맡고,
        결과는 여느 때처럼 기록하고 알립니다. 다음에 돌아오는 시각은 그대로 둡니다.
        사용자가 PC 앞에서 시킨 것이므로 "끝나면 다시 끄기"는 따르지 않습니다.

        @raises ApiError 없는 예약일 때(404), 명령 예약이 아닐 때(422),
            이미 수행을 기다리거나 수행하고 있을 때(409)
        """
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            row = await repository.get(schedule_id)
            if row is None:
                raise _not_found()
            if row.kind != ScheduleKind.COMMAND.value:
                raise _not_runnable()
            if await repository.has_open_run(row.id):
                raise _already_waiting()
            run = await repository.add_run(
                ScheduleRunRow(
                    schedule_id=row.id,
                    kind=row.kind,
                    title=row.title,
                    command=row.command,
                    unattended_grade=row.unattended_grade,
                    shuts_down_after=False,
                    expected_at=self._now(),
                    was_missed=False,
                    status=RunStatus.PENDING.value,
                )
            )
            return ScheduleRunStarted(run_id=run.id)

    async def delete_schedule(self, schedule_id: uuid.UUID) -> None:
        """
        예약 하나를 지웁니다.

        @raises ApiError 없는 예약일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            row = await repository.get(schedule_id)
            if row is None:
                raise _not_found()
            await repository.delete(row)
