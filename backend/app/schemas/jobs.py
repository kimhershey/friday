"""
@file jobs.py
@description schema — 작업 창(UI-04)이 읽는 작업의 목록, 한 건의 진행 기록의 응답 모양입니다.
@module backend.app.schemas.jobs

작업에 넘긴 값(payload)과 결과(result), 실패의 속 설명은 내주지 않습니다. 화면은 종류, 단계,
상태, 시각, 실패 코드로 문구를 고릅니다.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from shared.domain.jobs import JobEventKind, JobKind, JobStatus


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class JobView(_Schema):
    """
    작업 하나.

    @param id: 작업 번호
    @param kind: 작업의 종류
    @param status: 상태
    @param step: 지금 하고 있는(끝났으면 마지막으로 한) 단계의 이름. 시작 전이면 None
    @param step_number: 그 단계의 순번(1부터). 시작 전이거나 모르는 단계면 0
    @param step_count: 이 종류의 작업이 거치는 단계의 수
    @param progress: 진행 정도(0~1). 모르면 None
    @param is_cancel_requested: 취소를 요청해 두었는지. 처리기가 단계 사이에 보고 멈춥니다.
    @param error_code: 실패한 이유의 부호. 실패하지 않았으면 None
    @param created_at: 등록한 때(UTC)
    @param started_at: 시작한 때(UTC). 아직이면 None
    @param finished_at: 끝난 때(UTC). 아직이면 None
    """

    id: uuid.UUID
    kind: JobKind
    status: JobStatus
    step: str | None
    step_number: int
    step_count: int
    progress: float | None
    is_cancel_requested: bool
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobList(_Schema):
    """
    작업의 목록. 끝나지 않은 작업이 앞에 오고, 그 안에서는 새것부터입니다.

    @param items: 작업
    @param unfinished_count: 기다리거나 실행 중인 작업의 수(내준 목록 밖의 것도 셉니다)
    """

    items: list[JobView]
    unfinished_count: int


class JobEventView(_Schema):
    """
    작업의 진행 기록 한 줄.

    @param id: 기록 번호. 적힌 순서입니다.
    @param kind: 기록의 종류(단계, 알림, 끝남)
    @param message: 단계 기록이면 단계의 이름, 끝남 기록이면 끝난 상태, 알림이면 처리기가 적은 글
    @param created_at: 적은 때(UTC)
    """

    id: int
    kind: JobEventKind
    message: str
    created_at: datetime


class JobDetail(_Schema):
    """
    작업 한 건과 그 진행 기록.

    @param job: 작업
    @param events: 진행 기록(적힌 순서)
    """

    job: JobView
    events: list[JobEventView]
