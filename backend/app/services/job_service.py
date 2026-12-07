"""
@file job_service.py
@description service 계층(SVC-JOB) — 작업 큐의 작업을 읽고 취소를 요청합니다. 작업 창(UI-04)이 씁니다.
@module backend.app.services.job_service

작업을 실제로 돌리는 것은 작업 실행기입니다(규칙 4). 백엔드는 줄 세운 작업의 상태를 읽고,
취소는 표시만 남깁니다. 기다리던 작업은 바로 취소되고 실행 중인 작업은 처리기가 단계 사이에 멈춥니다.

작업에는 주인이 있는 것이 있습니다(가져오기는 모델, 묶음 만들기는 묶음, 평가는 평가 기록).
그런 작업의 취소는 주인 서비스에 맡겨, 주인의 기록이 "하는 중"으로 남지 않게 합니다.
"""

import logging
import uuid
from collections.abc import Mapping
from typing import Protocol

from sqlalchemy import func, select

from backend.app.core.errors import ApiError
from backend.app.schemas.jobs import JobDetail, JobEventView, JobList, JobView
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.jobs import JobEventRow, JobRow
from shared.domain.auto_score import AutoScoreStep
from shared.domain.backup import BackupStep
from shared.domain.datasets import DATASET_EXPORT_STEPS
from shared.domain.evals import MODEL_EVAL_STEPS
from shared.domain.jobs import (
    FINISHED_JOB_STATUSES,
    MODEL_IMPORT_STEPS,
    JobEventKind,
    JobKind,
    JobStatus,
)

logger = logging.getLogger(__name__)

# 작업의 종류마다 거치는 단계(차례대로). 화면의 "3 / 5"는 이 순서로 셉니다.
_STEPS_BY_KIND: dict[JobKind, tuple[str, ...]] = {
    JobKind.MODEL_IMPORT: tuple(step.value for step in MODEL_IMPORT_STEPS),
    JobKind.DATASET_EXPORT: tuple(step.value for step in DATASET_EXPORT_STEPS),
    JobKind.MODEL_EVAL: tuple(step.value for step in MODEL_EVAL_STEPS),
    JobKind.AUTO_SCORE: tuple(step.value for step in AutoScoreStep),
    JobKind.BACKUP: tuple(step.value for step in BackupStep),
}
_UNFINISHED = tuple(status.value for status in JobStatus if status not in FINISHED_JOB_STATUSES)
_KNOWN_KINDS = tuple(kind.value for kind in JobKind)
_KNOWN_EVENT_KINDS = frozenset(kind.value for kind in JobEventKind)


def _not_found() -> ApiError:
    return ApiError(404, "job_not_found", "없는 작업입니다.")


def _already_finished() -> ApiError:
    return ApiError(409, "job_already_finished", "이미 끝난 작업입니다.")


def _to_view(row: JobRow) -> JobView:
    """작업의 줄을 화면에 내줄 모양으로 바꿉니다. 넘긴 값, 결과, 실패의 속 설명은 싣지 않습니다."""
    kind = JobKind(row.kind)
    steps = _STEPS_BY_KIND[kind]
    step_number = steps.index(row.step) + 1 if row.step in steps else 0
    return JobView(
        id=row.id,
        kind=kind,
        status=JobStatus(row.status),
        step=row.step,
        step_number=step_number,
        step_count=len(steps),
        progress=row.progress,
        is_cancel_requested=row.cancel_requested,
        error_code=row.error_code,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def _to_event_view(row: JobEventRow) -> JobEventView:
    return JobEventView(
        id=row.id, kind=JobEventKind(row.kind), message=row.message, created_at=row.created_at
    )


class UnfinishedJobReader:
    """
    기다리거나 수행 중인 작업의 종류를 읽는 서비스.

    PC를 끄기 전에 프라이데이가 하던 작업을 알리는 데 씁니다(PW-06). 작업의 주인을 몰라도 되므로
    작업 서비스보다 먼저 만들 수 있습니다.
    """

    def __init__(self, *, session_factory: SessionFactory) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        """
        self._session_factory = session_factory

    async def kinds(self) -> list[JobKind]:
        """
        끝나지 않은 작업의 종류를 등록한 순서대로 내줍니다. 스스로 자주 도는 자동 점수 작업은 뺍니다.

        @returns: 작업마다 하나씩의 종류
        """
        statement = (
            select(JobRow.kind)
            .where(JobRow.status.in_(_UNFINISHED), JobRow.kind.in_(_KNOWN_KINDS))
            .order_by(JobRow.created_at, JobRow.id)
        )
        async with session_scope(self._session_factory) as session:
            values = (await session.execute(statement)).scalars().all()
        kinds = [JobKind(value) for value in values]
        return [kind for kind in kinds if kind is not JobKind.AUTO_SCORE]


class JobOwner(Protocol):
    """작업의 주인 — 자기 기록(모델, 묶음, 평가)을 고치면서 작업을 취소하는 서비스."""

    async def cancel_job(self, payload: Mapping[str, object]) -> None:
        """
        작업에 넘긴 값으로 자기 기록을 찾아, 작업의 취소를 요청하고 기록을 고칩니다.
        기록을 찾지 못하면 아무것도 하지 않습니다.
        """
        ...


class JobService:
    """작업 큐를 읽고 취소를 요청하는 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        owners: Mapping[JobKind, JobOwner] | None = None,
    ) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param owners: 작업의 종류별 주인. 주인이 없는 종류는 작업만 취소합니다.
        """
        self._session_factory = session_factory
        self._owners: Mapping[JobKind, JobOwner] = owners or {}

    async def list_jobs(self, *, limit: int) -> JobList:
        """
        작업을 내줍니다. 끝나지 않은 작업이 앞에 오고, 그 안에서는 새로 등록한 것부터입니다.

        @param limit: 최대 개수
        @returns: 작업의 목록과 끝나지 않은 작업의 수
        """
        is_unfinished = JobRow.status.in_(_UNFINISHED)
        statement = (
            select(JobRow)
            .where(JobRow.kind.in_(_KNOWN_KINDS))
            .order_by(is_unfinished.desc(), JobRow.created_at.desc())
            .limit(limit)
        )
        count = select(func.count()).select_from(JobRow).where(is_unfinished)
        async with session_scope(self._session_factory) as session:
            rows = (await session.execute(statement)).scalars().all()
            unfinished_count = (await session.execute(count)).scalar_one()
        return JobList(items=[_to_view(row) for row in rows], unfinished_count=unfinished_count)

    async def get_job(self, job_id: uuid.UUID) -> JobDetail:
        """
        작업 한 건과 그 진행 기록을 내줍니다.

        @param job_id: 작업 번호
        @raises ApiError 없는 작업일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            jobs = JobsRepository(session)
            row = await jobs.get(job_id)
            if row is None or row.kind not in _KNOWN_KINDS:
                raise _not_found()
            events = await jobs.list_events(job_id)
            return JobDetail(
                job=_to_view(row),
                events=[
                    _to_event_view(event) for event in events if event.kind in _KNOWN_EVENT_KINDS
                ],
            )

    async def cancel_job(self, job_id: uuid.UUID) -> JobView:
        """
        작업의 취소를 요청합니다. 주인이 있는 작업은 주인의 기록도 함께 고칩니다.

        @param job_id: 작업 번호
        @returns: 요청한 뒤의 작업. 기다리던 작업은 이미 취소된 상태입니다.
        @raises ApiError 없는 작업일 때(404), 이미 끝난 작업일 때(409)
        """
        # 1) 취소할 수 있는 작업인지 봅니다.
        async with session_scope(self._session_factory) as session:
            row = await JobsRepository(session).get(job_id)
            if row is None or row.kind not in _KNOWN_KINDS:
                raise _not_found()
            if JobStatus(row.status) in FINISHED_JOB_STATUSES:
                raise _already_finished()
            kind = JobKind(row.kind)
            payload = dict(row.payload)

        # 2) 주인이 있으면 주인에게 맡깁니다. 주인은 자기 기록을 고치면서 작업의 취소를 요청합니다.
        owner = self._owners.get(kind)
        if owner is not None:
            await owner.cancel_job(payload)

        # 3) 주인이 없거나 주인이 기록을 찾지 못했으면 작업만 취소합니다.
        async with session_scope(self._session_factory) as session:
            jobs = JobsRepository(session)
            row = await jobs.get(job_id)
            if row is None:
                raise _not_found()
            is_handled = JobStatus(row.status) in FINISHED_JOB_STATUSES or row.cancel_requested
            if not is_handled:
                await jobs.request_cancel(job_id)
                await session.refresh(row)
            view = _to_view(row)
        logger.info("작업의 취소를 요청했습니다 (job_id=%s, kind=%s)", job_id, kind.value)
        return view
