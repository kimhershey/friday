"""
@file test_backups.py
@description 백업 API가 지금 상태를 답하고, 주기를 바꾸고, "지금 백업"을 작업으로 넣는지 실제 PostgreSQL에서 확인합니다(NF-19).
@module backend.tests.test_backups
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.backup import SCHEDULE_SETTING_KEY, backup_file_key
from shared.domain.jobs import JobKind, JobStatus
from shared.protocol.service_token import build_authorization_value
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/backups"


@pytest.fixture
def session_factory(db_engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
async def clean_backups(session_factory: SessionFactory) -> AsyncIterator[None]:
    async def _clear() -> None:
        async with session_scope(session_factory) as session:
            await session.execute(delete(JobRow).where(JobRow.kind == JobKind.BACKUP.value))
            await SettingsRepository(session).delete(SCHEDULE_SETTING_KEY)

    await _clear()
    yield
    await _clear()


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


async def _jobs(session_factory: SessionFactory) -> list[JobRow]:
    async with session_scope(session_factory) as session:
        return list(await JobsRepository(session).list_recent(kind=JobKind.BACKUP))


async def test_overview_starts_with_daily_backups_and_no_files(
    client: httpx.AsyncClient, storage: LocalFileStorage
) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == {
        "schedule": "daily",
        "hour": 3,
        "keep": 7,
        "last_backup_at": None,
        "is_running": False,
        "last_error": None,
        "folder": str(storage.local_path(StorageKey("backups", "any")).parent),
        "files": [],
    }


async def test_overview_lists_backup_files_newest_first(
    client: httpx.AsyncClient, storage: LocalFileStorage
) -> None:
    older = datetime(2026, 12, 2, 18, tzinfo=UTC)
    newer = datetime(2026, 12, 3, 18, tzinfo=UTC)
    await storage.write_bytes(backup_file_key(older), b"12")
    await storage.write_bytes(backup_file_key(newer), b"12345")
    # 복원할 때 떠 둔 파일은 백업 목록에 넣지 않습니다.
    await storage.write_bytes(StorageKey("backups", "before-restore-20261203-000000.dump"), b"x")

    body = (await client.get(_PATH)).json()

    assert body["last_backup_at"] == "2026-12-03T18:00:00Z"
    assert body["files"] == [
        {
            "name": "friday-backup-20261203-180000.zip",
            "created_at": "2026-12-03T18:00:00Z",
            "size_bytes": 5,
        },
        {
            "name": "friday-backup-20261202-180000.zip",
            "created_at": "2026-12-02T18:00:00Z",
            "size_bytes": 2,
        },
    ]


async def test_schedule_can_be_changed(client: httpx.AsyncClient) -> None:
    response = await client.put(f"{_PATH}/settings", json={"schedule": "weekly"})

    assert response.status_code == 200
    assert response.json()["schedule"] == "weekly"
    assert (await client.get(_PATH)).json()["schedule"] == "weekly"


async def test_unknown_schedule_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.put(f"{_PATH}/settings", json={"schedule": "hourly"})

    assert response.status_code == 422
    assert (await client.get(_PATH)).json()["schedule"] == "daily"


async def test_backup_now_queues_a_job_and_does_not_run_it_here(
    client: httpx.AsyncClient, session_factory: SessionFactory, storage: LocalFileStorage
) -> None:
    response = await client.post(_PATH)

    assert response.status_code == 202
    assert response.json()["is_running"] is True
    [job] = await _jobs(session_factory)
    assert job.status == JobStatus.QUEUED.value
    # 백업 파일은 작업 실행기가 만듭니다. 요청 안에서 만들지 않습니다(규칙 4).
    assert await storage.list_objects("backups") == []


async def test_a_second_request_is_refused_while_one_is_being_made(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await client.post(_PATH)

    response = await client.post(_PATH)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "backup_in_progress"
    assert len(await _jobs(session_factory)) == 1


async def test_overview_shows_why_the_last_backup_failed(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    await client.post(_PATH)
    [job] = await _jobs(session_factory)
    async with session_scope(session_factory) as session:
        await JobsRepository(session).finish(
            job.id, JobStatus.FAILED, error_code="backup_dump_failed", error_detail="pg_dump 없음"
        )

    body = (await client.get(_PATH)).json()

    assert body["is_running"] is False
    assert body["last_error"] == "backup_dump_failed"


async def test_backups_need_the_web_service_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get(_PATH)).status_code == 401
        assert (await anonymous.post(_PATH)).status_code == 401
