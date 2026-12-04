"""
@file test_dataset_exports.py
@description 학습 데이터 묶음의 목록, 만들기 요청, 취소, 지우기 API를 실제 PostgreSQL로 확인합니다(TR-01, TR-06).
@module backend.tests.test_dataset_exports

파일을 만드는 일은 작업 실행기의 몫이라, 여기서는 작업이 등록되는지와 목록의 상태만 봅니다.
작업 실행기가 한 것처럼 목록을 채울 때는 저장소를 직접 씁니다.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.messages import Source, assistant_message, user_message
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.feedback import DatasetExportRow, TrainingSampleRow
from shared.db.tables.jobs import JobRow
from shared.domain.datasets import EXPORT_ID_PAYLOAD_KEY, MANIFEST_FILE, TRACE_STORE_FILE
from shared.domain.jobs import JobKind, JobStatus
from shared.protocol.service_token import build_authorization_value
from shared.storage.keys import dataset_export_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
_FILE_NAMES = (TRACE_STORE_FILE, MANIFEST_FILE)
_FILES: list[dict[str, Any]] = [
    {"name": TRACE_STORE_FILE, "size_bytes": 9, "sha256": "a" * 64},
    {"name": MANIFEST_FILE, "size_bytes": 3, "sha256": "b" * 64},
]


async def _clear(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
        await session.execute(delete(DatasetExportRow))
        await session.execute(delete(TrainingSampleRow))


@pytest.fixture
def session_factory(db_engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
async def clean_exports(session_factory: SessionFactory) -> AsyncIterator[None]:
    """묶음은 모든 대화의 표본으로 만들므로, 테스트마다 앞뒤로 비웁니다."""
    await _clear(session_factory)
    yield
    await _clear(session_factory)


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path)


@pytest.fixture
def app(db_engine: AsyncEngine, storage: LocalFileStorage) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, storage=storage)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _confirmed_sample(client: httpx.AsyncClient, session_factory: SessionFactory) -> None:
    """좋음으로 평가한 답 하나를 만들어 확정 표본이 하나 있게 합니다."""
    async with session_scope(session_factory) as session:
        repository = ConversationRepository(session)
        conversation = await repository.create()
        stored = await repository.append_turn(
            conversation.id,
            [user_message("안녕", source=Source.SCREEN), assistant_message("안녕하세요.")],
            turn_index=0,
            title=None,
        )
        answer_id = stored[-1].id
    response = await client.post(f"/messages/{answer_id}/feedback", json={"rating": "good"})
    assert response.status_code == 201, response.text


async def _create(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post("/dataset-exports")
    assert response.status_code == 202, response.text
    created: dict[str, Any] = response.json()
    return created


async def _list(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.get("/dataset-exports")
    assert response.status_code == 200, response.text
    listing: dict[str, Any] = response.json()
    return listing


async def _finish(
    session_factory: SessionFactory, storage: LocalFileStorage, export: dict[str, Any]
) -> None:
    """작업 실행기가 한 것처럼 파일을 두고 목록을 준비됨으로 바꿉니다."""
    for name in _FILE_NAMES:
        await storage.write_bytes(dataset_export_key(export["version"], name), b"x")
    async with session_scope(session_factory) as session:
        export_id = uuid.UUID(export["id"])
        row = await DatasetExportRepository(session).get(export_id)
        assert row is not None and row.job_id is not None
        await JobsRepository(session).finish(row.job_id, JobStatus.SUCCEEDED)
        await DatasetExportRepository(session).mark_ready(
            export_id,
            criteria={"min_feedback": 0.7},
            sample_count=1,
            mask_count=2,
            mask_counts={"phone": 2},
            files=_FILES,
            checksum="c" * 64,
            finished_at=_NOW,
        )


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        assert (await bare.get("/dataset-exports")).status_code == 401
        assert (await bare.post("/dataset-exports")).status_code == 401
        assert (await bare.delete(f"/dataset-exports/{uuid.uuid4()}")).status_code == 401


async def test_an_empty_list_tells_the_next_version(client: httpx.AsyncClient) -> None:
    listing = await _list(client)

    assert listing["items"] == []
    assert listing["is_building"] is False
    assert listing["next_version"] >= 1


async def test_creating_needs_a_confirmed_sample(client: httpx.AsyncClient) -> None:
    response = await client.post("/dataset-exports")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "export_no_samples"
    assert (await _list(client))["items"] == []


async def test_creating_registers_a_job_and_shows_the_bundle_as_building(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await _confirmed_sample(client, session_factory)
    expected_version = (await _list(client))["next_version"]

    created = await _create(client)

    assert created["version"] == expected_version
    assert created["status"] == "building"
    assert (created["sample_count"], created["files"], created["checksum"]) == (0, [], None)
    assert created["folder"] is None
    # 작업 큐에 묶음 번호를 든 작업이 하나 생깁니다. 파일은 여기서 만들지 않습니다(규칙 4).
    async with session_scope(session_factory) as session:
        jobs = await JobsRepository(session).list_unfinished(JobKind.DATASET_EXPORT)
        assert [job.payload for job in jobs] == [{EXPORT_ID_PAYLOAD_KEY: created["id"]}]

    listing = await _list(client)
    assert [item["id"] for item in listing["items"]] == [created["id"]]
    assert listing["is_building"] is True
    assert listing["next_version"] == expected_version + 1


async def test_only_one_bundle_is_built_at_a_time(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await _confirmed_sample(client, session_factory)
    await _create(client)

    response = await client.post("/dataset-exports")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "export_in_progress"


async def test_a_running_job_reports_its_step_and_progress(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)
    async with session_scope(session_factory) as session:
        jobs = JobsRepository(session)
        job = await jobs.claim_next([JobKind.DATASET_EXPORT])
        assert job is not None
        await jobs.set_step(job.id, "collect", progress=0.4)

    item = (await _list(client))["items"][0]

    assert item["id"] == created["id"]
    assert (item["step"], item["progress"]) == ("collect", 0.4)


async def test_a_ready_bundle_shows_counts_files_and_folder(
    client: httpx.AsyncClient, session_factory: SessionFactory, storage: LocalFileStorage
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)
    await _finish(session_factory, storage, created)

    listing = await _list(client)

    item = listing["items"][0]
    assert item["status"] == "ready"
    assert (item["sample_count"], item["mask_count"], item["total_bytes"]) == (1, 2, 12)
    assert item["checksum"] == "c" * 64
    assert item["files"] == _FILES
    assert (item["step"], item["progress"]) == (None, None)
    assert item["finished_at"] is not None
    expected_folder = storage.local_path(dataset_export_key(created["version"], MANIFEST_FILE))
    assert item["folder"] == str(expected_folder.parent)
    assert listing["is_building"] is False


async def test_cancelling_a_waiting_bundle_marks_it_failed_at_once(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)

    response = await client.post(f"/dataset-exports/{created['id']}/cancel")

    assert response.status_code == 200, response.text
    cancelled = response.json()
    assert (cancelled["status"], cancelled["error_code"]) == ("failed", "export_cancelled")
    async with session_scope(session_factory) as session:
        assert await JobsRepository(session).list_unfinished(JobKind.DATASET_EXPORT) == []
    # 멈춘 뒤에는 새로 만들 수 있습니다.
    assert (await _create(client))["version"] == created["version"] + 1


async def test_cancelling_a_running_bundle_asks_the_job_to_stop(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)
    async with session_scope(session_factory) as session:
        job = await JobsRepository(session).claim_next([JobKind.DATASET_EXPORT])
        assert job is not None
        job_id = job.id

    response = await client.post(f"/dataset-exports/{created['id']}/cancel")

    # 실행 중인 작업은 처리기가 멈추고 뒷정리하므로, 그때까지는 만드는 중으로 남습니다.
    assert response.json()["status"] == "building"
    async with session_scope(session_factory) as session:
        stored = await JobsRepository(session).get(job_id)
        assert stored is not None and stored.cancel_requested is True


async def test_cancelling_a_finished_bundle_changes_nothing(
    client: httpx.AsyncClient, session_factory: SessionFactory, storage: LocalFileStorage
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)
    await _finish(session_factory, storage, created)

    response = await client.post(f"/dataset-exports/{created['id']}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"


async def test_deleting_removes_the_files_and_the_row(
    client: httpx.AsyncClient, session_factory: SessionFactory, storage: LocalFileStorage
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)
    await _finish(session_factory, storage, created)

    response = await client.delete(f"/dataset-exports/{created['id']}")

    assert response.status_code == 204
    listing = await _list(client)
    assert listing["items"] == []
    for name in _FILE_NAMES:
        assert await storage.stat(dataset_export_key(created["version"], name)) is None
    # 지운 묶음의 번호는 다시 쓰지 않습니다.
    assert listing["next_version"] == created["version"] + 1


async def test_a_bundle_being_built_cannot_be_deleted(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await _confirmed_sample(client, session_factory)
    created = await _create(client)

    response = await client.delete(f"/dataset-exports/{created['id']}")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "export_in_progress"


async def test_unknown_bundles_are_not_found(client: httpx.AsyncClient) -> None:
    missing = uuid.uuid4()

    assert (await client.delete(f"/dataset-exports/{missing}")).status_code == 404
    response = await client.post(f"/dataset-exports/{missing}/cancel")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "dataset_export_not_found"
