"""
@file schedules.py
@description DB(CMN-DB-02) — 묶음 "예약"의 테이블 정의입니다(schedules, schedule_runs).
@module shared.db.tables.schedules

백엔드가 예약을 등록하고 고치며, 작업 실행기가 시각이 된 것을 읽어 울리거나 수행합니다(SC-01~07).
재부팅이나 정전 뒤에도 남도록 예약은 이 테이블에만 둡니다(SC-07).
"""

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base


class ScheduleRow(Base):
    """
    예약 하나.

    @param kind: 종류(alarm, reminder, command, power)
    @param title: 화면과 음성에 쓰는 이름
    @param command: 명령 예약이 시킬 일. 다른 종류에는 없습니다.
    @param repeat: 되풀이되는 방식(once, daily, weekdays, weekly)
    @param at_time: 사용자가 있는 곳의 시각(시간대 없음)
    @param on_date: 한 번만 하는 예약의 날짜
    @param weekdays: 매주 하는 예약의 요일(월요일이 0)
    @param is_enabled: 켜져 있는지
    @param wakes_pc: PC가 절전이나 최대 절전이면 깨워서 할지
    @param shuts_down_after: 끝나면 PC를 원래 상태로 되돌릴지(명령 예약)
    @param missed_policy: PC가 꺼져 있어 놓쳤을 때(skip, run)
    @param unattended_grade: 사람이 없을 때 써도 되는 도구의 가장 높은 등급(0~2)
    @param next_run_at: 다음에 돌아오는 시각. 꺼져 있거나 다시 오지 않으면 None
    @param last_run_at: 마지막으로 울리거나 수행한 시각
    """

    __tablename__ = "schedules"
    __table_args__ = (Index("ix_schedules_is_enabled_next_run_at", "is_enabled", "next_run_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    command: Mapped[str | None] = mapped_column(Text, nullable=True)
    repeat: Mapped[str] = mapped_column(String(16), nullable=False)
    at_time: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    on_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    weekdays: Mapped[list[int]] = mapped_column(JSONB, nullable=False, server_default="[]")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    wakes_pc: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    shuts_down_after: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    missed_policy: Mapped[str] = mapped_column(String(8), nullable=False, server_default="skip")
    unattended_grade: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ScheduleRunRow(Base):
    """
    예약이 한 번 돌아온 것(수행 기록).

    시각이 되면 작업 실행기의 예약 시계가 한 줄을 넣고, 울리는 쪽과 수행하는 쪽이 상태를 고쳐 갑니다.
    한 번짜리 예약은 돌아온 뒤 지우므로, 이름과 시킬 일을 여기에 옮겨 적어 둡니다.

    @param schedule_id: 돌아온 예약. 예약을 지우면 비웁니다.
    @param kind: 종류(예약에서 옮겨 적은 값)
    @param title: 이름(예약에서 옮겨 적은 값)
    @param command: 시킬 일(명령 예약)
    @param unattended_grade: 사람이 없을 때 써도 되는 도구의 가장 높은 등급(명령 예약)
    @param shuts_down_after: 끝나면 PC를 원래 상태로 되돌릴지(명령 예약)
    @param expected_at: 돌아올 예정이던 시각
    @param was_missed: 제때를 놓쳤는지
    @param status: 상태(shared.domain.schedules.RunStatus)
    @param ring_at: 알람이 울리기 시작한 시각. 조금 뒤에 다시 울리기로 했으면 다시 울릴 시각
    @param snooze_count: 다시 울리게 한 횟수
    @param result_summary: 수행한 결과의 짧은 글(명령 예약)
    @param reported_at: 사용자에게 알린 시각. 놓친 예약을 다음에 켜졌을 때 알리면 적습니다.
    @param finished_at: 끝난 시각
    """

    __tablename__ = "schedule_runs"
    __table_args__ = (Index("ix_schedule_runs_status_created_at", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("schedules.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    command: Mapped[str | None] = mapped_column(Text, nullable=True)
    unattended_grade: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    shuts_down_after: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    expected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    was_missed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    ring_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snooze_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
