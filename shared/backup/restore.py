"""
@file restore.py
@description 복원(DEP-RST-01) — 백업 파일로 DB와 사용자가 만든 파일을 되살립니다(NF-19).
@module shared.backup.restore

프라이데이를 멈춘 뒤 저장소 루트에서 부릅니다.
    python -m shared.backup.restore <백업 파일>
    python -m shared.backup.restore <백업 파일> --replace

순서: 백업 파일 확인 → 지금 DB에 자료가 있는지 확인 → 프로그램의 판 확인 → (있으면) 지금 DB를 따로 떠 두기
→ 지금 자료를 옆으로 옮겨 두고 DB 되살리기(실패하면 그대로 되돌림)
→ 변경 이력을 최신으로 올리기 → 백업하던 작업을 끝난 것으로 적기 → 파일 되살리기 → 없는 모델 파일 알리기.
모델 파일은 백업에 없으므로, 되살린 뒤 모델 창에서 다시 가져와야 합니다.
"""

import argparse
import asyncio
import logging
import sys
import tempfile
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine

from shared.backup.archive import (
    BackupArchiveError,
    extract_database,
    extract_storage_file,
    read_manifest,
)
from shared.backup.postgres_dumper import PostgresDumper
from shared.config.settings import (
    BackupSettings,
    DatabaseServerSettings,
    DatabaseSettings,
    LoggingSettings,
    StorageSettings,
)
from shared.db.engine import create_engine, create_session_factory, session_scope
from shared.db.migrate import upgrade_all
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.schema_repository import SchemaRepository
from shared.domain.backup import BACKUP_KIND, DATABASE_FILE, BackupManifest
from shared.domain.jobs import JobKind, JobStatus
from shared.logging.redaction import register_secret
from shared.ports.data_storage import DataStorage
from shared.ports.database_dump import DatabaseDumper, DatabaseDumpError
from shared.storage.keys import InvalidStorageKeyError, StorageKey
from shared.storage.local_file_storage import LocalFileStorage
from shared.system.commands import SubprocessRunner
from shared.system.postgres_server import (
    PostgresServerError,
    build_postgres_server,
    running_server,
)

logger = logging.getLogger(__name__)

_CHUNK_BYTES = 1024 * 1024
_SAFETY_STAMP = "%Y%m%d-%H%M%S"
_EXIT_FAILED = 1
_EXIT_REFUSED = 2


class RestoreError(Exception):
    """백업을 되살리지 못했을 때의 오류."""


class RestoreRefusedError(RestoreError):
    """
    지금 DB에 자료가 있어, 덮어써도 된다는 말 없이는 되살리지 않을 때의 오류.

    @param tables: 줄이 든 테이블의 이름
    """

    def __init__(self, tables: Sequence[str]) -> None:
        super().__init__("지금 DB에 자료가 있습니다")
        self.tables = tuple(tables)


@dataclass(frozen=True)
class RestoreReport:
    """
    되살린 결과.

    @param created_at: 백업을 만든 시각(UTC)
    @param restored_files: 되살린 Data Storage 파일의 수
    @param safety_copy: 덮어쓰기 전에 떠 둔 지금 DB의 저장 키. 떠 두지 않았으면 None
    @param missing_model_files: 목록에는 있지만 파일이 없는 모델의 이름
    """

    created_at: datetime
    restored_files: int
    safety_copy: str | None
    missing_model_files: tuple[str, ...]


async def _read_chunks(path: Path) -> AsyncIterator[bytes]:
    """파일을 조각으로 읽습니다."""
    source = await asyncio.to_thread(path.open, "rb")
    try:
        while chunk := await asyncio.to_thread(source.read, _CHUNK_BYTES):
            yield chunk
    finally:
        await asyncio.to_thread(source.close)


class BackupRestorer:
    """
    백업 파일 하나를 되살리는 일.

    @param engine: PostgreSQL 접속. DB를 되살린 뒤에는 열어 둔 접속을 닫고 새로 맺습니다.
    @param storage: Data Storage 어댑터
    @param dumper: DB를 떠 내고 되살리는 어댑터
    @param migrate: DB의 변경 이력을 최신으로 올리는 함수. 다른 스레드에서 부릅니다.
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        storage: DataStorage,
        dumper: DatabaseDumper,
        migrate: Callable[[], None],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._session_factory = create_session_factory(engine)
        self._storage = storage
        self._dumper = dumper
        self._migrate = migrate
        self._now = now

    async def restore(self, archive: Path, *, replace: bool) -> RestoreReport:
        """
        백업 파일을 되살립니다.

        @param archive: 백업 파일의 위치
        @param replace: 지금 DB에 자료가 있어도 덮어쓸지
        @returns: 되살린 결과
        @raises RestoreRefusedError: 지금 DB에 자료가 있는데 replace가 아닐 때
        @raises RestoreError: 백업 파일이 깨졌거나 DB를 되살리지 못했을 때
        """
        with tempfile.TemporaryDirectory(prefix="friday-restore-") as folder_name:
            folder = Path(folder_name)

            # 1) 백업 파일을 확인하고 DB를 떠 낸 파일을 꺼냅니다. 체크섬이 다르면 여기서 멈춥니다.
            try:
                manifest = await asyncio.to_thread(read_manifest, archive)
                dump_path = folder / DATABASE_FILE
                await asyncio.to_thread(extract_database, archive, manifest, dump_path)
            except BackupArchiveError as error:
                raise RestoreError(str(error)) from error

            # 2) 지금 DB에 자료가 있으면, 덮어써도 된다고 했을 때만 이어 갑니다.
            async with session_scope(self._session_factory) as session:
                filled_tables = await SchemaRepository(session).tables_with_rows()
            if filled_tables and not replace:
                raise RestoreRefusedError(filled_tables)

            # 3) 되살리는 프로그램이 DB 서버와 맞는지 DB에 손대기 전에 확인합니다.
            try:
                await self._dumper.ensure_restorable()
            except DatabaseDumpError as error:
                raise RestoreError(error.detail) from error

            # 4) 덮어쓰기 전에 지금 DB를 따로 떠 둡니다.
            safety_copy = await self._keep_safety_copy(folder) if filled_tables else None

            # 5) 지금 자료를 옆으로 옮겨 두고 되살린 뒤, 변경 이력을 최신으로 올립니다.
            #    중간에 실패하면 옮겨 둔 자료를 되돌려, DB가 되살리기 전 그대로 남습니다.
            await self._replace_database(dump_path)

            # 6) DB를 뜰 때 돌고 있던 백업 작업은 이 백업 파일을 만든 작업이므로, 끝난 것으로 적습니다.
            await self._close_backup_jobs(archive.name)

            # 7) 사용자가 만든 파일을 되살립니다.
            restored_files = await self._restore_files(archive, manifest, folder)

        # 8) 목록에는 있지만 파일이 없는 모델을 찾아 알립니다.
        missing = await self._missing_model_files()
        return RestoreReport(
            created_at=manifest.created_at,
            restored_files=restored_files,
            safety_copy=safety_copy,
            missing_model_files=tuple(missing),
        )

    async def _replace_database(self, dump_path: Path) -> None:
        """
        지금 자료를 옆으로 옮겨 두고, 떠 낸 파일로 DB를 되살린 뒤 변경 이력을 최신으로 올립니다.

        @param dump_path: DB를 떠 낸 파일의 위치
        @raises RestoreError: 되살리지 못했을 때. 이때 DB는 되살리기 전 그대로입니다.
        """
        async with session_scope(self._session_factory) as session:
            await SchemaRepository(session).set_aside()
        try:
            await self._dumper.restore(dump_path)
            # 테이블이 새로 만들어졌으므로, 옛 테이블을 기억하는 접속은 닫습니다.
            await self._engine.dispose()
            await asyncio.to_thread(self._migrate)
        except Exception as error:
            await self._engine.dispose()
            async with session_scope(self._session_factory) as session:
                await SchemaRepository(session).bring_back()
            await self._engine.dispose()
            detail = error.detail if isinstance(error, DatabaseDumpError) else str(error)
            raise RestoreError(f"{detail} (DB는 되살리기 전 그대로입니다)") from error

        async with session_scope(self._session_factory) as session:
            await SchemaRepository(session).drop_set_aside()

    async def _close_backup_jobs(self, archive_name: str) -> None:
        """
        끝나지 않은 것으로 남은 백업 작업을 성공으로 끝냅니다.

        백업 작업은 도는 중에 DB를 뜨므로, 떠 낸 DB에는 그 작업이 늘 '실행 중'으로 들어 있습니다.
        그대로 두면 다시 시작할 때 작업 큐가 그 백업을 한 번 더 합니다.

        @param archive_name: 되살린 백업 파일의 이름
        """
        async with session_scope(self._session_factory) as session:
            jobs = JobsRepository(session)
            for job in await jobs.list_unfinished(JobKind.BACKUP):
                await jobs.finish(
                    job.id, JobStatus.SUCCEEDED, result={"restored_from": archive_name}
                )

    async def _keep_safety_copy(self, folder: Path) -> str:
        """지금 DB를 떠서 Data Storage의 backups/에 두고 저장 키를 돌려줍니다."""
        stamp = self._now().strftime(_SAFETY_STAMP)
        key = StorageKey(kind=BACKUP_KIND, name=f"before-restore-{stamp}.dump")
        path = folder / "before-restore.dump"
        try:
            await self._dumper.dump(path)
        except DatabaseDumpError as error:
            raise RestoreError(error.detail) from error
        await self._storage.write_stream(key, _read_chunks(path))
        return str(key)

    async def _restore_files(self, archive: Path, manifest: BackupManifest, folder: Path) -> int:
        """백업 파일에 든 Data Storage의 파일을 하나씩 꺼내 제자리에 둡니다."""
        staging = folder / "file"
        for item in manifest.files:
            try:
                key = StorageKey.parse(item.key)
                await asyncio.to_thread(extract_storage_file, archive, item, staging)
            except (BackupArchiveError, InvalidStorageKeyError) as error:
                raise RestoreError(str(error)) from error
            await self._storage.write_stream(key, _read_chunks(staging))
        return len(manifest.files)

    async def _missing_model_files(self) -> list[str]:
        """모델 목록에서, 파일이 Data Storage에 없는 것의 이름을 모읍니다."""
        async with session_scope(self._session_factory) as session:
            models = await ModelsRepository(session).list_all()
            entries = [(model.name, model.storage_key) for model in models]

        missing: list[str] = []
        for name, storage_key in entries:
            if not storage_key:
                continue
            try:
                stored = await self._storage.stat(StorageKey.parse(storage_key))
            except InvalidStorageKeyError:
                stored = None
            if stored is None:
                missing.append(name)
        return missing


def _parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="프라이데이 백업 파일을 되살립니다")
    parser.add_argument("archive", type=Path, help="백업 파일(friday-backup-….zip)의 위치")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="지금 DB에 자료가 있어도 덮어씁니다. 덮어쓰기 전에 지금 DB를 backups/에 떠 둡니다",
    )
    return parser.parse_args(argv)


def _say(text: str, *, is_error: bool = False) -> None:
    """명령줄에 한 줄을 적습니다."""
    stream = sys.stderr if is_error else sys.stdout
    stream.write(f"{text}\n")


def _print_report(report: RestoreReport) -> None:
    """되살린 결과를 사람이 읽게 적습니다."""
    created = report.created_at.astimezone().strftime("%Y-%m-%d %H:%M")
    _say(f"백업({created})을 되살렸습니다. 파일 {report.restored_files}개.")
    if report.safety_copy is not None:
        _say(f"덮어쓰기 전의 DB는 Data Storage의 {report.safety_copy}에 떠 두었습니다.")
    if report.missing_model_files:
        names = ", ".join(report.missing_model_files)
        _say(f"모델 파일은 백업에 없습니다. 모델 창에서 다시 가져오세요: {names}")
    _say("이제 프라이데이를 다시 시작하세요.")


async def _run(archive: Path, *, replace: bool) -> RestoreReport:
    """설정을 읽어 복원기를 조립하고 돌립니다."""
    database = DatabaseSettings()
    register_secret(database.password.get_secret_value())
    backup = BackupSettings()
    # 함께 설치된 PostgreSQL을 쓰는 설치에서는 프라이데이를 멈추면 DB도 내려가 있으므로, 되살리는 동안 띄워 둡니다.
    server = build_postgres_server(
        server=DatabaseServerSettings(),
        database=database,
        logging=LoggingSettings(),
        runner=SubprocessRunner(),
    )
    try:
        async with running_server(server):
            return await _restore(archive, database, backup, replace=replace)
    except PostgresServerError as error:
        raise RestoreError(str(error)) from error


async def _restore(
    archive: Path, database: DatabaseSettings, backup: BackupSettings, *, replace: bool
) -> RestoreReport:
    """DB에 붙어 복원기를 조립하고 돌립니다."""
    database_url: URL = database.url
    engine = create_engine(database)
    try:
        restorer = BackupRestorer(
            engine=engine,
            storage=LocalFileStorage(StorageSettings().resolved_root),
            dumper=PostgresDumper(
                database=database,
                pg_dump_path=backup.pg_dump_path,
                pg_restore_path=backup.pg_restore_path,
                timeout_seconds=backup.timeout_seconds,
            ),
            migrate=lambda: upgrade_all(database_url),
        )
        return await restorer.restore(archive, replace=replace)
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    """
    명령줄 진입점.

    @returns: 끝난 부호. 0은 성공, 1은 실패, 2는 덮어쓰기를 허락받지 못함
    """
    arguments = _parse_arguments(sys.argv[1:] if argv is None else argv)
    if not arguments.archive.is_file():
        _say(f"백업 파일을 찾을 수 없습니다: {arguments.archive}", is_error=True)
        return _EXIT_FAILED

    try:
        report = asyncio.run(_run(arguments.archive, replace=arguments.replace))
    except RestoreRefusedError as error:
        tables = ", ".join(error.tables)
        _say(f"지금 DB에 자료가 있어 멈췄습니다({tables}).", is_error=True)
        _say("덮어쓰려면 --replace를 붙여 다시 부르세요.", is_error=True)
        return _EXIT_REFUSED
    except RestoreError as error:
        _say(f"되살리지 못했습니다: {error}", is_error=True)
        return _EXIT_FAILED

    _print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
