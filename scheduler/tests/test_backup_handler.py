"""
@file test_backup_handler.py
@description 백업 작업이 DB와 사용자가 만든 파일을 zip 하나로 묶는지, 오래된 백업을 지우는지, 때가 됐을 때만 작업을 넣는지 실제 PostgreSQL과 pg_dump로 확인합니다(NF-19).
@module scheduler.tests.test_backup_handler
"""

import shutil
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.jobs.backup.handler import BackupHandler
from scheduler.jobs.backup.planner import BackupPlanner
from scheduler.jobs.runner import JobRunner
from shared.backup.archive import read_manifest
from shared.backup.postgres_dumper import PostgresDumper
from shared.config.settings import BackupSettings, DatabaseSettings, JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.backup import SCHEDULE_SETTING_KEY, backup_file_key
from shared.domain.jobs import JobKind, JobStatus
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(shutil.which("pg_dump") is None, reason="pg_dump가 없습니다"),
]

_SEOUL = "Asia/Seoul"
_SETTINGS = BackupSettings(hour=3, keep=2, _env_file=None)


def _dumper(database: DatabaseSettings, *, pg_dump_path: str = "pg_dump") -> PostgresDumper:
    return PostgresDumper(
        database=database,
        pg_dump_path=pg_dump_path,
        pg_restore_path="pg_restore",
        timeout_seconds=120,
    )


class _Rig:
    """처리기와 준비물을 한데 묶은 시험대."""

    def __init__(
        self, session_factory: SessionFactory, database: DatabaseSettings, root: Path
    ) -> None:
        self.session_factory = session_factory
        self.database = database
        self.root = root
        self.storage = LocalFileStorage(root)
        self.now = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
        self.pg_dump_path = "pg_dump"
        self.planner = BackupPlanner(
            session_factory=session_factory,
            storage=self.storage,
            settings=_SETTINGS,
            timezone=_SEOUL,
            now=lambda: self.now,
        )

    def _runner(self) -> JobRunner:
        handler = BackupHandler(
            session_factory=self.session_factory,
            storage=self.storage,
            dumper=_dumper(self.database, pg_dump_path=self.pg_dump_path),
            keep=_SETTINGS.keep,
            now=lambda: self.now,
        )
        return JobRunner(
            session_factory=self.session_factory,
            handlers=[handler],
            settings=JobQueueSettings(poll_seconds=0.01, heartbeat_seconds=30, _env_file=None),
        )

    async def run_job(self) -> JobRow:
        """백업 작업을 하나 넣고 끝까지 돌린 뒤 그 작업을 내줍니다."""
        async with session_scope(self.session_factory) as session:
            job = await JobsRepository(session).create(JobKind.BACKUP, {})
            job_id = job.id
        assert await self._runner().run_once() is True
        return await self.job(job_id)

    async def job(self, job_id: object) -> JobRow:
        async with session_scope(self.session_factory) as session:
            row = await session.get(JobRow, job_id)
            assert row is not None
            return row

    async def set_schedule(self, value: str) -> None:
        async with session_scope(self.session_factory) as session:
            await SettingsRepository(session).set(SCHEDULE_SETTING_KEY, value)

    async def backup_names(self) -> list[str]:
        return [item.key.name for item in await self.storage.list_objects("backups")]


@pytest.fixture
async def rig(
    db_engine: AsyncEngine, test_database_settings: DatabaseSettings, tmp_path: Path
) -> AsyncIterator[_Rig]:
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
        await SettingsRepository(session).delete(SCHEDULE_SETTING_KEY)
    yield _Rig(session_factory, test_database_settings, tmp_path)


# ── 백업 만들기 ───────────────────────────────────────────


async def test_backup_holds_the_database_and_the_files_the_user_made(rig: _Rig) -> None:
    await rig.storage.write_bytes(StorageKey("samples", "s1/sample.jsonl"), b"sample")
    await rig.storage.write_bytes(StorageKey("exports", "v0001/manifest.json"), b"{}")
    await rig.storage.write_bytes(StorageKey("traces", "t1/input.json"), b"[]")
    # 모델 파일과 화면 그림은 넣지 않습니다.
    await rig.storage.write_bytes(StorageKey("models", "m1/model.gguf"), b"model")
    await rig.storage.write_bytes(StorageKey("captures", "screen/0000.png"), b"png")

    job = await rig.run_job()

    assert job.status == JobStatus.SUCCEEDED.value
    key = backup_file_key(rig.now)
    assert job.result == {
        "key": str(key),
        "size_bytes": (await rig.storage.stat(key) or pytest.fail("백업 파일이 없음")).size_bytes,
        "files": 3,
        "removed": 0,
    }
    manifest = read_manifest(rig.storage.local_path(key))
    assert manifest.created_at == rig.now
    assert [item.key for item in manifest.files] == [
        "samples/s1/sample.jsonl",
        "exports/v0001/manifest.json",
        "traces/t1/input.json",
    ]
    # 되살릴 때 변경 이력을 이어서 올릴 수 있게, 만들 때의 이력을 적어 둡니다.
    assert "feedback_0005" in manifest.revisions


async def test_old_backups_beyond_the_limit_are_removed(rig: _Rig) -> None:
    for day in (1, 2, 3):
        stamp = datetime(2026, 12, day, 18, tzinfo=UTC)
        await rig.storage.write_bytes(backup_file_key(stamp), b"old")
    # 복원할 때 떠 둔 파일은 백업으로 세지 않고 지우지도 않습니다.
    safety = StorageKey("backups", "before-restore-20261201-000000.dump")
    await rig.storage.write_bytes(safety, b"safety")

    job = await rig.run_job()

    assert job.result is not None
    assert job.result["removed"] == 2
    assert await rig.backup_names() == [
        safety.name,
        "friday-backup-20261203-180000.zip",
        "friday-backup-20261204-090000.zip",
    ]


async def test_backup_fails_cleanly_when_the_database_cannot_be_dumped(rig: _Rig) -> None:
    rig.pg_dump_path = "pg_dump-that-does-not-exist"

    job = await rig.run_job()

    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "backup_dump_failed"
    assert await rig.backup_names() == []


async def test_the_password_is_not_put_on_the_command_line(
    rig: _Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    seen: list[tuple[str, ...]] = []
    real = asyncio.create_subprocess_exec

    async def _spy(program: str, *arguments: str, **options: object) -> object:
        seen.append((program, *arguments))
        return await real(program, *arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _spy)

    job = await rig.run_job()

    assert job.status == JobStatus.SUCCEEDED.value
    password = rig.database.password.get_secret_value()
    assert seen
    assert all(password not in argument for call in seen for argument in call)


# ── 자동 백업 ─────────────────────────────────────────────


async def test_planner_queues_a_backup_when_there_is_none(rig: _Rig) -> None:
    job_id = await rig.planner.tick()

    assert job_id is not None
    assert (await rig.job(job_id)).kind == JobKind.BACKUP.value
    # 앞선 백업이 아직 끝나지 않았으면 또 넣지 않습니다.
    assert await rig.planner.tick() is None


async def test_planner_waits_until_the_next_backup_hour(rig: _Rig) -> None:
    zone = ZoneInfo(_SEOUL)
    # 오늘 03:00(서울) 뒤에 만든 백업이 있습니다.
    made_at = datetime(2026, 12, 4, 3, 5, tzinfo=zone).astimezone(UTC)
    await rig.storage.write_bytes(backup_file_key(made_at), b"zip")

    rig.now = datetime(2026, 12, 4, 23, 0, tzinfo=zone).astimezone(UTC)
    assert await rig.planner.tick() is None

    rig.now = datetime(2026, 12, 5, 3, 0, tzinfo=zone).astimezone(UTC)
    assert await rig.planner.tick() is not None


async def test_planner_follows_the_schedule_the_user_chose(rig: _Rig) -> None:
    await rig.set_schedule("off")
    assert await rig.planner.tick() is None

    # 매주로 바꾸면, 지난 일요일 뒤에 만든 백업이 있는 동안은 넣지 않습니다.
    await rig.set_schedule("weekly")
    made_at = datetime(2026, 11, 30, 12, tzinfo=UTC)
    await rig.storage.write_bytes(backup_file_key(made_at), b"zip")
    assert await rig.planner.tick() is None

    await rig.set_schedule("daily")
    assert await rig.planner.tick() is not None


async def test_planner_waits_an_hour_after_a_failed_backup(rig: _Rig) -> None:
    rig.pg_dump_path = "pg_dump-that-does-not-exist"
    failed = await rig.run_job()
    assert failed.finished_at is not None

    rig.now = failed.finished_at + timedelta(minutes=30)
    assert await rig.planner.tick() is None

    rig.now = failed.finished_at + timedelta(hours=1, minutes=1)
    assert await rig.planner.tick() is not None
