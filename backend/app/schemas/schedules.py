"""
@file schedules.py
@description 예약(SVC-SCHD) — 예약 API의 요청과 응답 모양입니다.
@module backend.app.schemas.schedules

화면의 예약 창(FW-07)이 쓰는 값입니다. 종류와 반복은 부호로만 보내고, 화면에 보일 문구는 웹이 고릅니다.
시각은 사용자가 있는 곳의 시각(시간대 없음)으로 주고받고, 다음에 돌아오는 시각은 시간대를 붙여 알립니다.
"""

import uuid
from datetime import date, datetime, time
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from shared.domain.schedules import (
    MAX_SCHEDULE_COMMAND_CHARACTERS,
    MAX_SCHEDULE_TITLE_CHARACTERS,
    MAX_UNATTENDED_GRADE,
    InvalidScheduleTimeError,
    MissedPolicy,
    Repeat,
    RunStatus,
    ScheduleKind,
    ScheduleTime,
)
from shared.domain.wake_status import WakeTimerState

_Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_SCHEDULE_TITLE_CHARACTERS
    ),
]
_Command = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_SCHEDULE_COMMAND_CHARACTERS
    ),
]
_UnattendedGrade = Annotated[int, Field(ge=0, le=MAX_UNATTENDED_GRADE)]

# 화면과 음성으로 만들 수 있는 종류. 미뤄 둔 전원 동작(power)은 전원 도구만 만듭니다.
CreatableKind = Literal[ScheduleKind.ALARM, ScheduleKind.REMINDER, ScheduleKind.COMMAND]


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ScheduleWhen(_Schema):
    """
    예약이 돌아오는 때.

    @param repeat: 되풀이되는 방식
    @param at: 사용자가 있는 곳의 시각
    @param on: 한 번만 하는 예약의 날짜
    @param weekdays: 매주 하는 예약의 요일(월요일이 0). 작은 것부터 겹치지 않게 적습니다.
    """

    repeat: Repeat
    at: time
    on: date | None = None
    weekdays: tuple[int, ...] = ()

    @model_validator(mode="after")
    def _parts_agree(self) -> Self:
        """반복 방식과 날짜, 요일이 서로 맞는지 봅니다."""
        try:
            self.to_domain()
        except InvalidScheduleTimeError as error:
            raise ValueError(str(error)) from error
        return self

    def to_domain(self) -> ScheduleTime:
        """도메인의 값으로 바꿉니다."""
        return ScheduleTime(repeat=self.repeat, at=self.at, on=self.on, weekdays=self.weekdays)

    @classmethod
    def from_domain(cls, spec: ScheduleTime) -> "ScheduleWhen":
        """도메인의 값에서 만듭니다."""
        return cls(repeat=spec.repeat, at=spec.at, on=spec.on, weekdays=spec.weekdays)


class ScheduleLastRun(_Schema):
    """
    예약이 마지막으로 돌아온 것(수행 기록)의 요약.

    @param status: 상태. 놓쳐서 건너뛴 것은 missed입니다.
    @param was_missed: 제때를 놓쳤는지(늦게라도 수행한 것을 포함)
    @param expected_at: 돌아올 예정이던 시각
    @param finished_at: 끝난 시각. 아직 끝나지 않았으면 None
    @param result_summary: 수행한 결과의 글(명령 예약)
    """

    status: RunStatus
    was_missed: bool
    expected_at: datetime
    finished_at: datetime | None
    result_summary: str | None


class ScheduleView(_Schema):
    """
    예약 하나.

    @param command: 명령 예약이 시킬 일. 다른 종류에는 없습니다.
    @param wakes_pc: PC가 절전이나 최대 절전이면 깨워서 할지
    @param shuts_down_after: 끝나면 PC를 원래 상태로 되돌릴지
    @param unattended_grade: 사람이 없을 때 써도 되는 도구의 가장 높은 등급
    @param next_run_at: 다음에 돌아오는 시각. 꺼져 있거나 다시 오지 않으면 None
    @param last_run: 마지막으로 돌아온 것의 요약. 아직 돌아온 적이 없으면 None
    """

    id: uuid.UUID
    kind: ScheduleKind
    title: str
    command: str | None
    when: ScheduleWhen
    is_enabled: bool
    wakes_pc: bool
    shuts_down_after: bool
    missed_policy: MissedPolicy
    unattended_grade: int
    next_run_at: datetime | None
    last_run_at: datetime | None
    created_at: datetime
    updated_at: datetime
    last_run: ScheduleLastRun | None = None


class ScheduleList(_Schema):
    """
    예약 목록.

    @param items: 조건에 맞는 예약(먼저 돌아오는 것부터)
    @param next_wake_at: 다음에 PC를 깨우는 시각. 깨울 예약이 없으면 None
    @param wake_timer: 작업 실행기가 건 깨우기 타이머의 상태. 아직 알려 온 적이 없으면 None.
        unsupported나 failed면 잠든 PC를 예약이 깨우지 못합니다.
    @param max_count: 둘 수 있는 최대 건수
    """

    items: list[ScheduleView]
    next_wake_at: datetime | None
    wake_timer: WakeTimerState | None = None
    max_count: int


class ScheduleRunStarted(_Schema):
    """
    "지금 한 번 실행"으로 넣은 수행 기록.

    @param run_id: 수행 기록의 번호. 결과가 나오면 같은 번호로 화면에 알립니다.
    """

    run_id: uuid.UUID


class ScheduleCreateBody(_Schema):
    """
    예약을 만드는 요청.

    @param wakes_pc: 비우면 종류에 따라 정합니다(알람은 깨우고, 그 밖은 깨우지 않습니다).
    """

    kind: CreatableKind
    title: _Title
    command: _Command | None = None
    when: ScheduleWhen
    is_enabled: bool = True
    wakes_pc: bool | None = None
    shuts_down_after: bool = False
    missed_policy: MissedPolicy = MissedPolicy.SKIP
    unattended_grade: _UnattendedGrade = 0


class ScheduleUpdateBody(_Schema):
    """예약을 고치는 요청. 적은 항목만 바꿉니다. 종류는 바꿀 수 없습니다."""

    title: _Title | None = None
    command: _Command | None = None
    when: ScheduleWhen | None = None
    is_enabled: bool | None = None
    wakes_pc: bool | None = None
    shuts_down_after: bool | None = None
    missed_policy: MissedPolicy | None = None
    unattended_grade: _UnattendedGrade | None = None
