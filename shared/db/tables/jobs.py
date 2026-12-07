"""
@file jobs.py
@description DB(CMN-DB-02) — 묶음 "작업"의 테이블 정의입니다(jobs, job_events, procedures).
@module shared.db.tables.jobs

백엔드가 작업을 등록하고 작업 실행기가 읽어 수행합니다(IF-04, 규칙 4). 모델 가져오기처럼
오래 걸리는 일은 HTTP 요청 안에서 하지 않고 여기에 줄을 세웁니다.
이름을 붙여 저장한 절차(procedures)도 이 묶음에 둡니다(AG-07).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base
from shared.domain.procedures import MAX_PROCEDURE_NAME_CHARACTERS


class JobRow(Base):
    """
    작업 하나.

    @param kind: 작업의 종류(예: model_import). 작업 실행기의 처리기 등록부와 짝을 맞춥니다.
    @param payload: 처리기에 넘기는 값
    @param status: 상태(queued, running, succeeded, failed, cancelled)
    @param step: 지금 하고 있는 단계의 이름
    @param progress: 진행 정도(0~1)
    @param cancel_requested: 취소 요청이 들어왔는지. 처리기가 단계 사이에 확인합니다.
    @param heartbeat_at: 처리기가 마지막으로 살아 있다고 알린 시각
    @param reported_at: 끝난 것을 사용자에게 알릴지 살핀 시각. 백엔드가 끝난 작업을 말로 알릴 때 적습니다(AG-06).
    """

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created_at", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    step: Mapped[str | None] = mapped_column(String(100), nullable=True)
    progress: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JobEventRow(Base):
    """
    작업의 진행 기록 한 줄(추가 전용).

    @param kind: 기록의 종류(step, progress, log, finished)
    """

    __tablename__ = "job_events"
    __table_args__ = (Index("ix_job_events_job_id_id", "job_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProcedureRow(Base):
    """
    이름을 붙여 저장한 절차 하나(AG-07).

    @param name: 사용자가 붙인 이름(보이는 그대로)
    @param name_key: 이름을 견주는 값(빈칸과 대소문자를 뗀 것). 같은 값의 절차는 하나만 둡니다.
    @param steps: 사람의 말로 적은 단계(차례대로)
    @param run_count: 실행한 횟수
    @param last_run_at: 마지막으로 실행한 시각
    """

    __tablename__ = "procedures"
    __table_args__ = (UniqueConstraint("name_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(MAX_PROCEDURE_NAME_CHARACTERS), nullable=False)
    name_key: Mapped[str] = mapped_column(String(MAX_PROCEDURE_NAME_CHARACTERS), nullable=False)
    steps: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
