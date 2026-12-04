"""
@file test_backup_restore.py
@description 백업 파일로 DB와 파일을 되살리는지, 자료가 있는 DB는 허락 없이 덮어쓰지 않는지 실제 PostgreSQL과 pg_dump, pg_restore로 확인합니다(NF-19).
@module shared.tests.test_backup_restore

테스트 DB를 통째로 비웠다가 되살리므로, 끝나면 변경 이력이 모두 적용된 상태인지 다시 확인합니다.
"""

import asyncio
import shutil
import stat
import tempfile
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from shared.backup.archive import SourceFile, write_archive
from shared.backup.postgres_dumper import PostgresDumper
from shared.backup.restore import BackupRestorer, RestoreError, RestoreRefusedError
from shared.config.settings import DatabaseSettings
from shared.db.bundles import TABLE_BUNDLES
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.migrate import upgrade_all
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.schema_repository import SchemaRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.models import ModelRow
from shared.db.tables.schedules import ScheduleRow
from shared.domain.jobs import JobKind, JobStatus
from shared.ports.database_dump import DatabaseDumpError
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_HAS_TOOLS = shutil.which("pg_dump") is not None and shutil.which("pg_restore") is not None
pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not _HAS_TOOLS, reason="pg_dump나 pg_restore가 없습니다"),
]

_SETTING_KEY = "test.backup.note"
_CREATED_AT = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
_SAMPLE_KEY = StorageKey("samples", "s1/sample.jsonl")


class _Rig:
    """복원기와 준비물을 한데 묶은 시험대."""

    def __init__(
        self, engine: AsyncEngine, database: DatabaseSettings, url: str, root: Path
    ) -> None:
        self.engine = engine
        self.session_factory: SessionFactory = create_session_factory(engine)
        self.root = root
        self.storage = LocalFileStorage(root / "storage")
        self.dumper = PostgresDumper(
            database=database,
            pg_dump_path="pg_dump",
            pg_restore_path="pg_restore",
            timeout_seconds=120,
        )
        self.database = database
        self.url = url
        self.migrated = 0
        self.restorer = self.restorer_with(self.dumper)

    def restorer_with(
        self, dumper: PostgresDumper, *, migrate_fails: bool = False
    ) -> BackupRestorer:
        """떠 내는 프로그램을 바꿔 끼운 복원기를 만듭니다."""

        def _migrate() -> None:
            self.migrated += 1
            if migrate_fails:
                raise RuntimeError("변경 이력을 올리지 못함")
            upgrade_all(self.url)

        return BackupRestorer(
            engine=self.engine,
            storage=self.storage,
            dumper=dumper,
            migrate=_migrate,
            now=lambda: datetime(2026, 12, 5, 1, 2, 3, tzinfo=UTC),
        )

    def dumper_with(
        self, *, pg_dump: str = "pg_dump", pg_restore: str = "pg_restore"
    ) -> PostgresDumper:
        """프로그램의 위치를 바꾼 어댑터를 만듭니다."""
        return PostgresDumper(
            database=self.database,
            pg_dump_path=pg_dump,
            pg_restore_path=pg_restore,
            timeout_seconds=120,
        )

    def program_of_another_version(self, name: str) -> str:
        """판을 물으면 서버에 없는 판(99)이라고 답하는 가짜 프로그램을 만듭니다."""
        path = self.root / name
        path.write_text(f"#!/bin/sh\necho '{name} (PostgreSQL) 99.0'\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return str(path)

    async def has_set_aside(self) -> bool:
        async with session_scope(self.session_factory) as session:
            return await SchemaRepository(session).has_set_aside()

    async def make_backup(self) -> Path:
        """지금 DB와 표본 파일 하나로 백업 파일을 만듭니다."""
        await self.storage.write_bytes(_SAMPLE_KEY, b"sample-v1")
        async with session_scope(self.session_factory) as session:
            revisions = await SchemaRepository(session).revisions()
        dump_path = self.root / "database.dump"
        await self.dumper.dump(dump_path)
        archive = self.root / "friday-backup-20261204-090000.zip"
        write_archive(
            archive,
            database_dump=dump_path,
            files=[SourceFile(key=str(_SAMPLE_KEY), path=self.storage.local_path(_SAMPLE_KEY))],
            revisions=revisions,
            created_at=_CREATED_AT,
        )
        return archive

    async def note(self) -> object:
        async with session_scope(self.session_factory) as session:
            return await SettingsRepository(session).get(_SETTING_KEY)

    async def set_note(self, value: str) -> None:
        async with session_scope(self.session_factory) as session:
            await SettingsRepository(session).set(_SETTING_KEY, value)

    async def add_schedule(self, title: str) -> uuid.UUID:
        async with session_scope(self.session_factory) as session:
            row = ScheduleRow(kind="alarm", title=title, repeat="daily", at_time=time(7, 30))
            return (await SchedulesRepository(session).add(row)).id

    async def schedule_title(self, schedule_id: uuid.UUID) -> str | None:
        async with session_scope(self.session_factory) as session:
            row = await SchedulesRepository(session).get(schedule_id)
            return None if row is None else row.title

    async def empty_database(self) -> None:
        """새 PC처럼, 테이블이 하나도 없는 DB로 만듭니다."""
        async with session_scope(self.session_factory) as session:
            await SchemaRepository(session).reset()
        await self.engine.dispose()


@pytest.fixture
async def rig(
    db_engine: AsyncEngine,
    test_database_settings: DatabaseSettings,
    migrated_database_url: str,
) -> AsyncIterator[_Rig]:
    with tempfile.TemporaryDirectory() as folder:
        rig = _Rig(db_engine, test_database_settings, migrated_database_url, Path(folder))
        async with session_scope(rig.session_factory) as session:
            await SettingsRepository(session).delete(_SETTING_KEY)
        try:
            yield rig
        finally:
            # 어떻게 끝났든, 다른 테스트가 쓸 수 있게 변경 이력을 모두 적용한 상태로 둡니다.
            await db_engine.dispose()
            async with session_scope(rig.session_factory) as session:
                await SchemaRepository(session).drop_set_aside()
            await asyncio.to_thread(upgrade_all, migrated_database_url)
            async with session_scope(rig.session_factory) as session:
                await SettingsRepository(session).delete(_SETTING_KEY)


async def test_restore_into_a_new_pc_brings_back_schedules_and_files(rig: _Rig) -> None:
    await rig.set_note("백업할 때의 값")
    schedule_id = await rig.add_schedule("아침 알람")
    archive = await rig.make_backup()
    # 새 PC: DB도 Data Storage도 비어 있습니다.
    await rig.empty_database()
    await rig.storage.delete(_SAMPLE_KEY)

    report = await rig.restorer.restore(archive, replace=False)

    assert report.created_at == _CREATED_AT
    assert report.restored_files == 1
    assert report.safety_copy is None
    assert await rig.note() == "백업할 때의 값"
    assert await rig.schedule_title(schedule_id) == "아침 알람"
    assert await rig.storage.read_bytes(_SAMPLE_KEY) == b"sample-v1"
    # 되살린 뒤에 변경 이력을 최신으로 올립니다.
    assert rig.migrated == 1
    async with session_scope(rig.session_factory) as session:
        assert len(await SchemaRepository(session).revisions()) == len(TABLE_BUNDLES)


async def test_the_backup_job_that_made_the_dump_is_not_run_again(rig: _Rig) -> None:
    # 백업 작업은 도는 중에 DB를 뜨므로, 떠 낸 DB에는 그 작업이 '실행 중'으로 들어 있습니다.
    async with session_scope(rig.session_factory) as session:
        jobs = JobsRepository(session)
        job_id = (await jobs.create(JobKind.BACKUP, {})).id
        claimed = await jobs.claim_next([JobKind.BACKUP])
    assert claimed is not None and claimed.id == job_id
    archive = await rig.make_backup()
    await rig.empty_database()

    await rig.restorer.restore(archive, replace=False)

    async with session_scope(rig.session_factory) as session:
        jobs = JobsRepository(session)
        assert await jobs.list_unfinished(JobKind.BACKUP) == []
        restored = await jobs.get(job_id)
        assert restored is not None
        assert restored.status == JobStatus.SUCCEEDED.value
        assert restored.result == {"restored_from": archive.name}
        # 다른 테스트에 남지 않게 지웁니다.
        await session.delete(restored)


async def test_a_database_with_data_is_not_overwritten_without_consent(rig: _Rig) -> None:
    await rig.set_note("백업할 때의 값")
    archive = await rig.make_backup()
    await rig.set_note("그 뒤에 바꾼 값")

    with pytest.raises(RestoreRefusedError) as refused:
        await rig.restorer.restore(archive, replace=False)

    assert "settings" in refused.value.tables
    assert await rig.note() == "그 뒤에 바꾼 값"
    assert rig.migrated == 0


async def test_replace_keeps_a_copy_of_the_current_database_first(rig: _Rig) -> None:
    await rig.set_note("백업할 때의 값")
    archive = await rig.make_backup()
    await rig.set_note("그 뒤에 바꾼 값")
    later_schedule = await rig.add_schedule("백업 뒤에 만든 예약")
    await rig.storage.write_bytes(_SAMPLE_KEY, b"sample-v2")

    report = await rig.restorer.restore(archive, replace=True)

    assert await rig.note() == "백업할 때의 값"
    assert await rig.schedule_title(later_schedule) is None
    assert await rig.storage.read_bytes(_SAMPLE_KEY) == b"sample-v1"
    assert report.safety_copy == "backups/before-restore-20261205-010203.dump"
    assert await rig.storage.stat(StorageKey.parse(report.safety_copy)) is not None


async def test_models_whose_files_are_not_in_the_backup_are_reported(rig: _Rig) -> None:
    name = f"backup-test-{uuid.uuid4().hex[:8]}"
    async with session_scope(rig.session_factory) as session:
        model = await ModelsRepository(session).add(
            ModelRow(
                name=name,
                version="1",
                kind="chat",
                model_format="gguf",
                origin_kind="upload",
                origin_ref="model.gguf",
                status="ready",
                storage_key=f"models/{uuid.uuid4()}/model.gguf",
            )
        )
        model_id = model.id
    try:
        archive = await rig.make_backup()

        report = await rig.restorer.restore(archive, replace=True)

        assert name in report.missing_model_files
    finally:
        async with session_scope(rig.session_factory) as session:
            await ModelsRepository(session).delete(model_id)


async def test_a_damaged_backup_is_refused_before_the_database_is_touched(rig: _Rig) -> None:
    await rig.set_note("지금의 값")
    damaged = rig.root / "friday-backup-20261204-090000.zip"
    damaged.write_bytes(b"not a zip file")

    with pytest.raises(RestoreError):
        await rig.restorer.restore(damaged, replace=True)

    assert await rig.note() == "지금의 값"
    assert rig.migrated == 0


async def test_a_restore_tool_of_another_version_is_refused_before_the_database_is_touched(
    rig: _Rig,
) -> None:
    await rig.set_note("백업할 때의 값")
    archive = await rig.make_backup()
    await rig.set_note("지금의 값")
    other = rig.dumper_with(pg_restore=rig.program_of_another_version("pg_restore"))

    with pytest.raises(RestoreError) as caught:
        await rig.restorer_with(other).restore(archive, replace=True)

    # 서버보다 새 판의 pg_restore는 서버가 모르는 설정을 보내 실패하므로, 시작하기 전에 막습니다.
    assert "FRIDAY_BACKUP_PG_RESTORE_PATH" in str(caught.value)
    assert "(99)" in str(caught.value)
    assert await rig.note() == "지금의 값"
    assert rig.migrated == 0
    assert not await rig.has_set_aside()


async def test_a_dump_tool_of_another_version_makes_no_backup(rig: _Rig) -> None:
    other = rig.dumper_with(pg_dump=rig.program_of_another_version("pg_dump"))
    target = rig.root / "never.dump"

    with pytest.raises(DatabaseDumpError) as caught:
        await other.dump(target)

    # 서버와 다른 판으로 뜬 파일은 되살리지 못할 수 있으므로 만들지 않습니다.
    assert "FRIDAY_BACKUP_PG_DUMP_PATH" in caught.value.detail
    assert not target.exists()


async def test_a_failed_restore_leaves_the_database_as_it_was(rig: _Rig) -> None:
    schedule_id = await rig.add_schedule("지금 있는 알람")
    await rig.set_note("지금의 값")
    archive = await rig.make_backup()
    # DB는 되살렸지만 그 뒤에 변경 이력을 올리다 실패한 경우입니다.
    failing = rig.restorer_with(rig.dumper, migrate_fails=True)

    with pytest.raises(RestoreError) as caught:
        await failing.restore(archive, replace=True)

    assert "되살리기 전 그대로" in str(caught.value)
    assert await rig.note() == "지금의 값"
    assert await rig.schedule_title(schedule_id) == "지금 있는 알람"
    assert not await rig.has_set_aside()
    async with session_scope(rig.session_factory) as session:
        assert len(await SchemaRepository(session).revisions()) == len(TABLE_BUNDLES)


async def test_data_set_aside_by_an_interrupted_restore_is_brought_back_first(rig: _Rig) -> None:
    await rig.set_note("백업할 때의 값")
    archive = await rig.make_backup()
    # 지난번 되살리기가 자료를 옆으로 옮긴 직후에 꺼진 경우입니다.
    async with session_scope(rig.session_factory) as session:
        await SchemaRepository(session).set_aside()
    await rig.engine.dispose()

    report = await rig.restorer.restore(archive, replace=False)

    assert report.restored_files == 1
    assert await rig.note() == "백업할 때의 값"
    assert not await rig.has_set_aside()
