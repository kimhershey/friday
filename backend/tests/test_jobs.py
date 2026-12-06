"""
@file test_jobs.py
@description 작업 창이 읽는 작업 API(UI-04) — 목록의 순서, 단계의 순번, 진행 기록, 취소를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_jobs
"""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.services.job_service import UnfinishedJobReader
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.feedback import DatasetExportRow
from shared.db.tables.jobs import JobRow
from shared.domain.backup import BackupStep
from shared.domain.datasets import (
    EXPORT_ID_PAYLOAD_KEY,
    DatasetExportStatus,
    DatasetExportStep,
)
from shared.domain.jobs import JobEventKind, JobKind, JobStatus
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


@pytest.fixture
def factory(db_engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
async def clean_jobs(factory: SessionFactory) -> AsyncIterator[None]:
    """다른 시험이 남긴 작업 없이 시작하고, 만든 작업을 남기지 않습니다."""
    async with session_scope(factory) as session:
        await session.execute(delete(JobRow))
    yield
    async with session_scope(factory) as session:
        await session.execute(delete(JobRow))


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _queue(factory: SessionFactory, kind: JobKind, **payload: Any) -> uuid.UUID:
    """작업 하나를 줄 세웁니다."""
    async with session_scope(factory) as session:
        job = await JobsRepository(session).create(kind, payload)
        return job.id


async def _start(factory: SessionFactory, kind: JobKind) -> uuid.UUID:
    """기다리는 작업 가운데 그 종류의 가장 오래된 것을 작업 실행기처럼 집어 듭니다."""
    async with session_scope(factory) as session:
        job = await JobsRepository(session).claim_next([kind])
        assert job is not None
        return job.id


# ── 끝나지 않은 작업 읽기 ────────────────────────────────


async def test_the_reader_gives_unfinished_jobs_in_order_without_auto_scoring(
    factory: SessionFactory,
) -> None:
    finished = await _queue(factory, JobKind.BACKUP)
    await _start(factory, JobKind.BACKUP)
    async with session_scope(factory) as session:
        await JobsRepository(session).finish(finished, JobStatus.SUCCEEDED)
    await _queue(factory, JobKind.MODEL_IMPORT)
    await _start(factory, JobKind.MODEL_IMPORT)
    await _queue(factory, JobKind.AUTO_SCORE)
    await _queue(factory, JobKind.DATASET_EXPORT)

    kinds = await UnfinishedJobReader(session_factory=factory).kinds()

    # 끝난 백업과, 스스로 자주 도는 자동 점수 작업은 알리지 않습니다.
    assert kinds == [JobKind.MODEL_IMPORT, JobKind.DATASET_EXPORT]


# ── 목록 ─────────────────────────────────────────────────


async def test_unfinished_jobs_come_first_and_then_the_newest(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    finished = await _queue(factory, JobKind.BACKUP)
    await _start(factory, JobKind.BACKUP)
    async with session_scope(factory) as session:
        await JobsRepository(session).finish(finished, JobStatus.SUCCEEDED)
    running = await _queue(factory, JobKind.DATASET_EXPORT)
    await _start(factory, JobKind.DATASET_EXPORT)
    waiting = await _queue(factory, JobKind.MODEL_EVAL)
    failed = await _queue(factory, JobKind.AUTO_SCORE)
    await _start(factory, JobKind.AUTO_SCORE)
    async with session_scope(factory) as session:
        await JobsRepository(session).finish(
            failed, JobStatus.FAILED, error_code="engine_unavailable", error_detail="속 설명"
        )

    body = (await client.get("/jobs")).json()

    assert [(item["id"], item["status"]) for item in body["items"]] == [
        (str(waiting), "queued"),
        (str(running), "running"),
        (str(failed), "failed"),
        (str(finished), "succeeded"),
    ]
    assert body["unfinished_count"] == 2
    # 실패한 이유는 부호만 내줍니다. 넘긴 값, 결과, 속 설명은 싣지 않습니다.
    failed_item = body["items"][2]
    assert failed_item["error_code"] == "engine_unavailable"
    assert not {"payload", "result", "error_detail"} & failed_item.keys()


async def test_the_step_is_counted_in_the_order_of_its_kind(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    job_id = await _queue(factory, JobKind.DATASET_EXPORT, export_id="비밀이 아닌 값")
    before = (await client.get("/jobs")).json()["items"][0]
    assert (before["step"], before["step_number"], before["step_count"]) == (None, 0, 3)

    await _start(factory, JobKind.DATASET_EXPORT)
    async with session_scope(factory) as session:
        await JobsRepository(session).set_step(job_id, DatasetExportStep.WRITE.value, progress=0.6)

    item = (await client.get("/jobs")).json()["items"][0]
    assert (item["step"], item["step_number"], item["step_count"]) == ("write", 2, 3)
    assert item["progress"] == pytest.approx(0.6)
    assert item["started_at"] is not None
    assert item["finished_at"] is None


async def test_the_list_is_limited(client: httpx.AsyncClient, factory: SessionFactory) -> None:
    for _ in range(3):
        await _queue(factory, JobKind.BACKUP)

    body = (await client.get("/jobs", params={"limit": 2})).json()

    assert len(body["items"]) == 2
    # 끝나지 않은 작업의 수는 내준 목록 밖의 것도 셉니다.
    assert body["unfinished_count"] == 3
    assert (await client.get("/jobs", params={"limit": 0})).status_code == 422


# ── 한 건과 진행 기록 ─────────────────────────────────────────


async def test_a_job_comes_with_its_record_in_order(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    job_id = await _queue(factory, JobKind.BACKUP)
    await _start(factory, JobKind.BACKUP)
    async with session_scope(factory) as session:
        jobs = JobsRepository(session)
        await jobs.set_step(job_id, BackupStep.DUMP.value, progress=0.1)
        await jobs.add_event(job_id, JobEventKind.LOG, "표 12개를 떠 냈습니다")
        await jobs.set_step(job_id, BackupStep.COLLECT.value, progress=0.4)
        await jobs.finish(job_id, JobStatus.SUCCEEDED)

    body = (await client.get(f"/jobs/{job_id}")).json()

    assert body["job"]["status"] == "succeeded"
    assert (body["job"]["step_number"], body["job"]["step_count"]) == (2, 4)
    assert [(event["kind"], event["message"]) for event in body["events"]] == [
        ("step", "dump"),
        ("log", "표 12개를 떠 냈습니다"),
        ("step", "collect"),
        ("finished", "succeeded"),
    ]


async def test_a_missing_job_is_not_found(client: httpx.AsyncClient) -> None:
    missing = uuid.uuid4()

    assert (await client.get(f"/jobs/{missing}")).status_code == 404
    assert (await client.post(f"/jobs/{missing}/cancel")).json()["error"]["code"] == "job_not_found"
    assert (await client.get("/jobs/not-a-number")).status_code == 422


# ── 취소 ─────────────────────────────────────────────────


async def test_a_waiting_job_is_cancelled_at_once(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    job_id = await _queue(factory, JobKind.MODEL_EVAL)

    response = await client.post(f"/jobs/{job_id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["finished_at"] is not None


async def test_a_running_job_is_asked_to_stop(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    job_id = await _queue(factory, JobKind.DATASET_EXPORT)
    await _start(factory, JobKind.DATASET_EXPORT)

    response = await client.post(f"/jobs/{job_id}/cancel")

    # 실행 중인 작업은 표시만 남기고, 처리기가 단계 사이에 보고 멈춥니다.
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["is_cancel_requested"]) == ("running", True)


async def test_a_finished_job_cannot_be_cancelled(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    job_id = await _queue(factory, JobKind.BACKUP)
    await client.post(f"/jobs/{job_id}/cancel")

    again = await client.post(f"/jobs/{job_id}/cancel")

    assert again.status_code == 409
    assert again.json()["error"]["code"] == "job_already_finished"


async def test_the_jobs_need_the_web_token(app: FastAPI, factory: SessionFactory) -> None:
    job_id = await _queue(factory, JobKind.BACKUP)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get("/jobs")).status_code == 401
        assert (await anonymous.get(f"/jobs/{job_id}")).status_code == 401
        assert (await anonymous.post(f"/jobs/{job_id}/cancel")).status_code == 401


async def test_cancelling_an_export_job_also_closes_the_bundle(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    """주인이 있는 작업을 취소하면 주인의 기록(묶음)이 "만드는 중"으로 남지 않습니다."""
    async with session_scope(factory) as session:
        exports = DatasetExportRepository(session)
        export = await exports.create()
        job = await JobsRepository(session).create(
            JobKind.DATASET_EXPORT, {EXPORT_ID_PAYLOAD_KEY: str(export.id)}
        )
        await exports.set_job(export.id, job.id)
        export_id, job_id = export.id, job.id

    try:
        response = await client.post(f"/jobs/{job_id}/cancel")

        assert response.status_code == 200
        assert response.json()["status"] == "cancelled"
        async with session_scope(factory) as session:
            closed = await DatasetExportRepository(session).get(export_id)
            assert closed is not None
            assert (closed.status, closed.error_code) == (
                DatasetExportStatus.FAILED.value,
                "export_cancelled",
            )
    finally:
        async with session_scope(factory) as session:
            await session.execute(delete(DatasetExportRow).where(DatasetExportRow.id == export_id))


async def test_a_job_whose_owner_record_is_gone_is_still_cancelled(
    client: httpx.AsyncClient, factory: SessionFactory
) -> None:
    """주인이 기록을 찾지 못해도(지워진 모델) 작업은 취소됩니다."""
    job_id = await _queue(factory, JobKind.MODEL_IMPORT, model_id=str(uuid.uuid4()))

    response = await client.post(f"/jobs/{job_id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
