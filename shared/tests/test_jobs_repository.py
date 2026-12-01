"""
@file test_jobs_repository.py
@description 작업 저장소(IF-04)의 큐 동작을 실제 PostgreSQL로 확인합니다.
@module shared.tests.test_jobs_repository
"""

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncEngine

from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.jobs import (
    MODEL_IMPORT_STEPS,
    JobEventKind,
    JobKind,
    JobStatus,
    ModelImportStep,
    model_import_step_number,
)

pytestmark = pytest.mark.db


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    """다른 테스트가 남긴 작업을 비운 세션 공장. 가장 오래된 작업을 집는 순서를 확인하려면 큐가 비어 있어야 합니다."""
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await session.execute(delete(JobRow))
    yield factory


def test_import_steps_are_numbered_from_one() -> None:
    assert len(MODEL_IMPORT_STEPS) == 7
    assert model_import_step_number(ModelImportStep.RECEIVE.value) == 1
    assert model_import_step_number(ModelImportStep.TRIAL_LOAD.value) == 5
    assert model_import_step_number(ModelImportStep.REGISTER.value) == 7
    assert model_import_step_number(None) == 0
    assert model_import_step_number("unknown") == 0


async def test_jobs_are_claimed_oldest_first_and_only_once(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        first = await jobs.create(JobKind.MODEL_IMPORT, {"model_id": "first"})
        second = await jobs.create(JobKind.MODEL_IMPORT, {"model_id": "second"})
        first_id, second_id = first.id, second.id
        # 같은 트랜잭션 안에서는 등록 시각이 같으므로 순서를 벌려 둡니다.
        await session.execute(
            update(JobRow)
            .where(JobRow.id == second_id)
            .values(created_at=JobRow.created_at + timedelta(seconds=1))
        )

    async with session_scope(session_factory) as session:
        claimed = await JobsRepository(session).claim_next([JobKind.MODEL_IMPORT])
        assert claimed is not None
        assert claimed.id == first_id
        assert claimed.status == JobStatus.RUNNING.value
        assert claimed.attempt == 1
        assert claimed.started_at is not None

    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        next_job = await jobs.claim_next([JobKind.MODEL_IMPORT])
        assert next_job is not None
        assert next_job.id == second_id
        assert await jobs.claim_next([JobKind.MODEL_IMPORT]) is None
        assert await jobs.claim_next([]) is None


async def test_steps_progress_and_finish_are_recorded(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        job_id = (await jobs.create(JobKind.MODEL_IMPORT, {"model_id": "m"})).id
        await jobs.claim_next([JobKind.MODEL_IMPORT])
        await jobs.set_step(job_id, ModelImportStep.VERIFY_FILE.value, progress=0.2)
        assert await jobs.heartbeat(job_id, progress=0.3) is False
        await jobs.add_event(job_id, JobEventKind.LOG, "체크섬 확인", {"algorithm": "sha256"})
        await jobs.finish(job_id, JobStatus.SUCCEEDED, result={"size_bytes": 10})

    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        job = await jobs.get(job_id)
        assert job is not None
        assert job.status == JobStatus.SUCCEEDED.value
        assert job.step == ModelImportStep.VERIFY_FILE.value
        assert job.progress == 1.0
        assert job.result == {"size_bytes": 10}
        assert job.finished_at is not None

        events = await jobs.list_events(job_id)
        assert [event.kind for event in events] == ["step", "log", "finished"]
        assert len(await jobs.list_events(job_id, after_id=events[0].id)) == 2
        assert await jobs.list_unfinished(JobKind.MODEL_IMPORT) == []
        assert [recent.id for recent in await jobs.list_recent(kind=JobKind.MODEL_IMPORT)] == [
            job_id
        ]


async def test_cancel_ends_queued_jobs_and_flags_running_ones(
    session_factory: SessionFactory,
) -> None:
    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        running_id = (await jobs.create(JobKind.MODEL_IMPORT, {"model_id": "running"})).id
        await jobs.claim_next([JobKind.MODEL_IMPORT])
        queued_id = (await jobs.create(JobKind.MODEL_IMPORT, {"model_id": "queued"})).id

        assert await jobs.request_cancel(queued_id) is True
        assert await jobs.request_cancel(running_id) is True

    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        queued = await jobs.get(queued_id)
        running = await jobs.get(running_id)
        assert queued is not None and running is not None
        assert queued.status == JobStatus.CANCELLED.value
        assert running.status == JobStatus.RUNNING.value
        assert running.cancel_requested is True

        # 처리기는 살아 있다고 알릴 때 취소 요청을 읽습니다.
        assert await jobs.heartbeat(running_id) is True
        # 이미 끝난 작업은 다시 취소할 수 없습니다.
        assert await jobs.request_cancel(queued_id) is False


async def test_finish_refuses_unfinished_status(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        job_id = (await jobs.create(JobKind.MODEL_IMPORT, {})).id
        with pytest.raises(ValueError, match="끝난 상태"):
            await jobs.finish(job_id, JobStatus.RUNNING)


async def test_stale_jobs_are_requeued_then_failed(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        job_id = (await jobs.create(JobKind.MODEL_IMPORT, {"model_id": "stale"})).id
        await jobs.claim_next([JobKind.MODEL_IMPORT])

        # 살아 있다는 알림이 방금 온 작업은 건드리지 않습니다.
        assert await jobs.requeue_stale(stale_seconds=60, max_attempts=2) == []

    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        touched = await jobs.requeue_stale(stale_seconds=0, max_attempts=2)
        assert [job.id for job in touched] == [job_id]
        requeued = await jobs.get(job_id)
        assert requeued is not None
        assert requeued.status == JobStatus.QUEUED.value

        # 두 번째로 집어 갑니다.
        await jobs.claim_next([JobKind.MODEL_IMPORT])

    # 그 뒤에도 멈추면 시도 횟수를 다 써 실패로 끝납니다.
    async with session_scope(session_factory) as session:
        touched = await JobsRepository(session).requeue_stale(stale_seconds=0, max_attempts=2)
        assert [(job.id, job.status) for job in touched] == [(job_id, JobStatus.FAILED.value)]

    async with session_scope(session_factory) as session:
        failed = await JobsRepository(session).get(job_id)
        assert failed is not None
        assert failed.status == JobStatus.FAILED.value
        assert failed.error_code == "worker_lost"
