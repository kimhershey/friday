"""
@file test_job_runner.py
@description 작업 실행기(SCH-QUEUE)가 작업을 집어 처리하고 결과, 실패, 취소를 적는지 실제 PostgreSQL로 확인합니다.
@module scheduler.tests.test_job_runner
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.jobs.ports import JobCancelledError, JobContext, JobError
from scheduler.jobs.runner import JobRunner
from shared.config.settings import JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.jobs import JobKind, JobStatus

pytestmark = pytest.mark.db

_Behavior = Callable[[JobContext], Awaitable[dict[str, Any] | None]]


class _Handler:
    """정해 준 대로 움직이는 시험용 처리기."""

    kind = JobKind.MODEL_IMPORT

    def __init__(self, behavior: _Behavior) -> None:
        self._behavior = behavior
        self.unfinished: list[tuple[uuid.UUID, JobStatus, str | None]] = []

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        return await self._behavior(job)

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        self.unfinished.append((job.job_id, status, error_code))


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await session.execute(delete(JobRow))
    yield factory


def _settings(**overrides: Any) -> JobQueueSettings:
    values: dict[str, Any] = {"poll_seconds": 0.01, "heartbeat_seconds": 0.01, "_env_file": None}
    values.update(overrides)
    return JobQueueSettings(**values)


async def _enqueue(session_factory: SessionFactory, payload: dict[str, Any]) -> uuid.UUID:
    async with session_scope(session_factory) as session:
        return (await JobsRepository(session).create(JobKind.MODEL_IMPORT, payload)).id


async def _read(session_factory: SessionFactory, job_id: uuid.UUID) -> JobRow:
    async with session_scope(session_factory) as session:
        job = await JobsRepository(session).get(job_id)
        assert job is not None
        return job


def _runner(session_factory: SessionFactory, handler: _Handler, **settings: Any) -> JobRunner:
    return JobRunner(
        session_factory=session_factory, handlers=[handler], settings=_settings(**settings)
    )


async def test_job_is_processed_and_result_recorded(session_factory: SessionFactory) -> None:
    seen: list[tuple[str, int]] = []

    async def behavior(job: JobContext) -> dict[str, Any]:
        seen.append((str(job.payload["model_id"]), job.attempt))
        await job.enter_step("verify_file", progress=0.3)
        await job.log("확인 끝", {"ok": True})
        await job.report_progress(0.5)
        return {"size_bytes": 12}

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {"model_id": "m1"})
    runner = _runner(session_factory, handler)

    assert await runner.run_once() is True
    assert await runner.run_once() is False

    job = await _read(session_factory, job_id)
    assert seen == [("m1", 1)]
    assert job.status == JobStatus.SUCCEEDED.value
    assert job.result == {"size_bytes": 12}
    assert job.step == "verify_file"
    assert job.progress == 1.0
    assert handler.unfinished == []
    async with session_scope(session_factory) as session:
        kinds = [event.kind for event in await JobsRepository(session).list_events(job_id)]
    assert kinds == ["step", "log", "finished"]


async def test_job_error_is_recorded_with_code_and_handler_cleans_up(
    session_factory: SessionFactory,
) -> None:
    async def behavior(_job: JobContext) -> None:
        raise JobError("checksum_mismatch", "체크섬이 다릅니다")

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {})

    await _runner(session_factory, handler).run_once()

    job = await _read(session_factory, job_id)
    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "checksum_mismatch"
    assert job.error_detail == "체크섬이 다릅니다"
    assert handler.unfinished == [(job_id, JobStatus.FAILED, "checksum_mismatch")]


async def test_unexpected_error_keeps_only_the_error_kind(session_factory: SessionFactory) -> None:
    async def behavior(_job: JobContext) -> None:
        raise RuntimeError("https://user:secret@example.test/model.gguf 실패")

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {})

    await _runner(session_factory, handler).run_once()

    job = await _read(session_factory, job_id)
    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "job_failed"
    assert job.error_detail == "RuntimeError"
    assert handler.unfinished == [(job_id, JobStatus.FAILED, "job_failed")]


async def test_cancel_request_reaches_running_handler(session_factory: SessionFactory) -> None:
    started = asyncio.Event()

    async def behavior(job: JobContext) -> None:
        started.set()
        # 취소 요청이 전해질 때까지 단계 사이를 돌며 확인합니다.
        for _ in range(500):
            await asyncio.sleep(0.01)
            job.raise_if_cancelled()
        raise AssertionError("취소 요청이 전해지지 않았습니다")

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {})
    task = asyncio.create_task(_runner(session_factory, handler).run_once())

    await started.wait()
    async with session_scope(session_factory) as session:
        assert await JobsRepository(session).request_cancel(job_id) is True
    await task

    job = await _read(session_factory, job_id)
    assert job.status == JobStatus.CANCELLED.value
    assert handler.unfinished == [(job_id, JobStatus.CANCELLED, None)]


async def test_enter_step_stops_cancelled_job(session_factory: SessionFactory) -> None:
    async def behavior(job: JobContext) -> None:
        job.mark_cancel_requested()
        await job.enter_step("verify_file")

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {})

    await _runner(session_factory, handler).run_once()

    job = await _read(session_factory, job_id)
    assert job.status == JobStatus.CANCELLED.value
    assert job.step is None


async def test_lost_job_is_requeued_then_failed_with_cleanup(
    session_factory: SessionFactory,
) -> None:
    async def behavior(_job: JobContext) -> None:
        raise JobCancelledError

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {})
    # 다른 작업자가 집어 간 뒤 죽은 상황을 만듭니다.
    async with session_scope(session_factory) as session:
        await JobsRepository(session).claim_next([JobKind.MODEL_IMPORT])

    runner = _runner(session_factory, handler, stale_seconds=0.001, max_attempts=1)
    await asyncio.sleep(0.01)
    assert await runner.run_once() is False

    job = await _read(session_factory, job_id)
    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "worker_lost"
    assert handler.unfinished == [(job_id, JobStatus.FAILED, "worker_lost")]


async def test_run_stops_on_signal(session_factory: SessionFactory) -> None:
    async def behavior(_job: JobContext) -> dict[str, Any]:
        return {}

    handler = _Handler(behavior)
    job_id = await _enqueue(session_factory, {})
    stop_event = asyncio.Event()
    task = asyncio.create_task(_runner(session_factory, handler).run(stop_event))

    for _ in range(200):
        await asyncio.sleep(0.01)
        if (await _read(session_factory, job_id)).status == JobStatus.SUCCEEDED.value:
            break
    stop_event.set()
    await asyncio.wait_for(task, timeout=2)

    assert (await _read(session_factory, job_id)).status == JobStatus.SUCCEEDED.value


def test_duplicate_handlers_are_refused(db_engine: AsyncEngine) -> None:
    async def behavior(_job: JobContext) -> None:
        return None

    factory = create_session_factory(db_engine)
    with pytest.raises(ValueError, match="두 번"):
        JobRunner(
            session_factory=factory,
            handlers=[_Handler(behavior), _Handler(behavior)],
            settings=_settings(),
        )
