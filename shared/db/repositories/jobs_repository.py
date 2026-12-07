"""
@file jobs_repository.py
@description DB(CMN-DB-10) — 작업 저장소. jobs, job_events에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.jobs_repository

백엔드는 작업을 등록하고 진행을 읽으며, 작업 실행기는 작업을 집어 가 단계와 결과를 적습니다(IF-04).
두 프로그램은 이 테이블로만 이어지므로, 긴 작업이 HTTP 요청 안에서 돌지 않습니다(규칙 4).
"""

import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.jobs import JobEventRow, JobRow
from shared.domain.jobs import FINISHED_JOB_STATUSES, JobEventKind, JobKind, JobStatus

_UNFINISHED_STATUSES = (JobStatus.QUEUED.value, JobStatus.RUNNING.value)

# 작업자가 죽어 끝낸 작업에 적는 오류 부호.
WORKER_LOST_ERROR_CODE = "worker_lost"


class JobsRepository:
    """작업 큐와 진행 기록의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ── 등록과 조회 (백엔드) ─────────────────────────────────

    async def create(self, kind: JobKind, payload: dict[str, Any]) -> JobRow:
        """
        작업을 큐에 넣습니다.

        @param kind: 작업의 종류
        @param payload: 처리기에 넘기는 값. 비밀 값과 절대경로는 넣지 않습니다.
        @returns 등록된 작업
        """
        job = JobRow(kind=kind.value, payload=payload, status=JobStatus.QUEUED.value)
        self._session.add(job)
        await self._session.flush()
        await self._session.refresh(job)
        return job

    async def get(self, job_id: uuid.UUID) -> JobRow | None:
        """작업 하나를 읽습니다."""
        return await self._session.get(JobRow, job_id)

    async def list_recent(
        self, *, kind: JobKind | None = None, limit: int = 50
    ) -> Sequence[JobRow]:
        """
        작업을 새로 등록한 것부터 내줍니다.

        @param kind: 이 종류만. 비우면 전부
        @param limit: 최대 개수
        """
        statement = select(JobRow).order_by(JobRow.created_at.desc()).limit(limit)
        if kind is not None:
            statement = statement.where(JobRow.kind == kind.value)
        return (await self._session.execute(statement)).scalars().all()

    async def list_unfinished(self, kind: JobKind) -> Sequence[JobRow]:
        """
        아직 끝나지 않은(기다리는 중, 실행 중) 작업을 오래된 것부터 내줍니다.

        @param kind: 작업의 종류
        """
        statement = (
            select(JobRow)
            .where(JobRow.kind == kind.value, JobRow.status.in_(_UNFINISHED_STATUSES))
            .order_by(JobRow.created_at)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def claim_unreported_finished(self, *, limit: int = 20) -> Sequence[JobRow]:
        """
        끝났지만 아직 사용자에게 알릴지 살피지 않은 작업을 먼저 끝난 것부터 잠가 내줍니다(AG-06).

        부른 쪽이 `reported_at`을 적어야 다음에 다시 나오지 않습니다.

        @param limit: 최대 건수
        """
        statement = (
            select(JobRow)
            .where(JobRow.finished_at.is_not(None), JobRow.reported_at.is_(None))
            .order_by(JobRow.finished_at, JobRow.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def request_cancel(self, job_id: uuid.UUID) -> bool:
        """
        작업의 취소를 요청합니다. 기다리던 작업은 바로 취소되고, 실행 중인 작업은 처리기가
        단계 사이에 요청을 보고 멈춥니다.

        @returns 취소했거나 취소를 요청했으면 True. 없는 작업이거나 이미 끝났으면 False
        """
        job = await self.get(job_id)
        if job is None or JobStatus(job.status) in FINISHED_JOB_STATUSES:
            return False

        # 아직 아무도 집어 가지 않은 작업은 여기서 끝냅니다.
        if job.status == JobStatus.QUEUED.value:
            await self.finish(job_id, JobStatus.CANCELLED)
            return True

        await self._session.execute(
            update(JobRow).where(JobRow.id == job_id).values(cancel_requested=True)
        )
        return True

    async def list_events(self, job_id: uuid.UUID, *, after_id: int = 0) -> Sequence[JobEventRow]:
        """
        작업의 진행 기록을 적힌 순서로 내줍니다.

        @param after_id: 이 번호 뒤의 기록만
        """
        statement = (
            select(JobEventRow)
            .where(JobEventRow.job_id == job_id, JobEventRow.id > after_id)
            .order_by(JobEventRow.id)
        )
        return (await self._session.execute(statement)).scalars().all()

    # ── 집어 가기와 진행 (작업 실행기) ────────────────────────────

    async def claim_next(self, kinds: Sequence[JobKind]) -> JobRow | None:
        """
        기다리는 작업 가운데 가장 오래된 것을 집어 실행 중으로 바꿉니다.
        여러 작업자가 동시에 불러도 같은 작업을 두 번 집지 않습니다.

        @param kinds: 이 작업자가 처리할 수 있는 종류
        @returns 집은 작업. 없으면 None
        """
        if not kinds:
            return None
        statement = (
            select(JobRow)
            .where(
                JobRow.status == JobStatus.QUEUED.value,
                JobRow.kind.in_([kind.value for kind in kinds]),
            )
            .order_by(JobRow.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        job = (await self._session.execute(statement)).scalar_one_or_none()
        if job is None:
            return None

        await self._session.execute(
            update(JobRow)
            .where(JobRow.id == job.id)
            .values(
                status=JobStatus.RUNNING.value,
                attempt=JobRow.attempt + 1,
                started_at=func.now(),
                heartbeat_at=func.now(),
            )
        )
        await self._session.refresh(job)
        return job

    async def set_step(
        self, job_id: uuid.UUID, step: str, *, progress: float | None = None
    ) -> None:
        """
        작업이 들어선 단계를 적고 진행 기록에 남깁니다.

        @param step: 단계 이름
        @param progress: 전체 진행 정도(0~1)
        """
        await self._session.execute(
            update(JobRow)
            .where(JobRow.id == job_id)
            .values(step=step, progress=progress, heartbeat_at=func.now())
        )
        await self.add_event(job_id, JobEventKind.STEP, step)

    async def heartbeat(self, job_id: uuid.UUID, *, progress: float | None = None) -> bool:
        """
        작업이 살아 있다고 알리고, 취소 요청이 들어왔는지 읽습니다.

        @param progress: 전체 진행 정도(0~1). 비우면 그대로 둡니다.
        @returns 취소 요청이 들어와 있으면 True
        """
        values: dict[str, Any] = {"heartbeat_at": func.now()}
        if progress is not None:
            values["progress"] = progress
        result = await self._session.execute(
            update(JobRow)
            .where(JobRow.id == job_id)
            .values(**values)
            .returning(JobRow.cancel_requested)
        )
        return bool(result.scalar_one_or_none())

    async def add_event(
        self,
        job_id: uuid.UUID,
        kind: JobEventKind,
        message: str = "",
        data: dict[str, Any] | None = None,
    ) -> None:
        """
        진행 기록 한 줄을 더합니다.

        @param message: 사람이 읽는 글. 비밀 값은 넣지 않습니다.
        @param data: 함께 남길 값
        """
        self._session.add(JobEventRow(job_id=job_id, kind=kind.value, message=message, data=data))
        await self._session.flush()

    async def finish(
        self,
        job_id: uuid.UUID,
        status: JobStatus,
        *,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_detail: str | None = None,
    ) -> None:
        """
        작업을 끝냅니다.

        @param status: 끝난 상태(성공, 실패, 취소)
        @param result: 처리 결과
        @param error_code: 실패한 이유의 부호
        @param error_detail: 실패한 이유의 설명
        @raises ValueError 끝난 상태가 아닌 값을 넘겼을 때
        """
        if status not in FINISHED_JOB_STATUSES:
            raise ValueError(f"끝난 상태가 아닙니다: {status}")
        values: dict[str, Any] = {
            "status": status.value,
            "result": result,
            "error_code": error_code,
            "error_detail": error_detail,
            "finished_at": func.now(),
        }
        if status is JobStatus.SUCCEEDED:
            values["progress"] = 1.0
        await self._session.execute(update(JobRow).where(JobRow.id == job_id).values(**values))
        await self.add_event(job_id, JobEventKind.FINISHED, status.value)

    async def requeue_stale(self, *, stale_seconds: float, max_attempts: int) -> list[JobRow]:
        """
        처리기가 죽어 멈춘 작업을 다시 큐에 넣습니다. 시도 횟수를 다 쓴 작업은 실패로 끝냅니다.

        @param stale_seconds: 이 시간 동안 살아 있다는 알림이 없으면 멈춘 것으로 봅니다.
        @param max_attempts: 한 작업을 집어 갈 수 있는 최대 횟수
        @returns 다시 큐에 넣었거나 실패로 끝낸 작업. 상태로 둘을 가릅니다.
        """
        threshold = func.now() - timedelta(seconds=stale_seconds)
        statement = (
            select(JobRow)
            .where(JobRow.status == JobStatus.RUNNING.value, JobRow.heartbeat_at < threshold)
            .with_for_update(skip_locked=True)
        )
        stale_jobs = list((await self._session.execute(statement)).scalars().all())

        for job in stale_jobs:
            if job.attempt >= max_attempts:
                await self.finish(
                    job.id,
                    JobStatus.FAILED,
                    error_code=WORKER_LOST_ERROR_CODE,
                    error_detail="작업자가 응답하지 않아 작업을 끝냈습니다",
                )
                await self._session.refresh(job)
                continue
            job.status = JobStatus.QUEUED.value
            job.cancel_requested = False
        await self._session.flush()
        return stale_jobs
