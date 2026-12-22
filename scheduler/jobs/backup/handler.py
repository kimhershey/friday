"""
@file handler.py
@description 백업(SCH-JOBS) — DB 전체와 사용자가 만든 파일을 zip 하나로 묶어 Data Storage의 backups/에 둡니다(NF-19).
@module scheduler.jobs.backup.handler

떠 내기 → 모으기 → 쓰기 → 오래된 것 지우기의 네 단계입니다. 모델 파일은 다시 가져올 수 있어 넣지 않습니다.
백업 파일은 이 PC 밖으로 보내지 않습니다(NF-06). 옮기는 일은 사용자가 직접 합니다.
"""

import asyncio
import logging
import tempfile
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from scheduler.jobs.ports import JobContext, JobError
from shared.backup.archive import SourceFile, write_archive
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schema_repository import SchemaRepository
from shared.domain.backup import (
    BACKED_UP_STORAGE_KINDS,
    BACKUP_KIND,
    DATABASE_FILE,
    BackupStep,
    backup_created_at,
    backup_file_key,
)
from shared.domain.jobs import JobKind, JobStatus
from shared.ports.data_storage import DataStorage, ListableStorage, LocalPathStorage, StoredObject
from shared.ports.database_dump import DatabaseDumper, DatabaseDumpError

logger = logging.getLogger(__name__)

_ARCHIVE_NAME = "backup.zip"
_CHUNK_BYTES = 1024 * 1024
_DUMP_FAILED_CODE = "backup_dump_failed"
_WRITE_FAILED_CODE = "backup_write_failed"

# 단계가 시작될 때의 전체 진행 정도.
_STEP_PROGRESS: dict[BackupStep, float] = {
    BackupStep.DUMP: 0.0,
    BackupStep.COLLECT: 0.5,
    BackupStep.WRITE: 0.6,
    BackupStep.PRUNE: 0.95,
}


class BackupStorage(DataStorage, ListableStorage, LocalPathStorage, Protocol):
    """백업이 쓰는 저장소. 종류를 훑고, 파일의 위치를 풀 수 있어야 합니다."""


def backup_objects(objects: list[StoredObject]) -> list[StoredObject]:
    """
    backups/의 파일 가운데 백업 파일만 골라 만든 순서로 놓습니다.

    @param objects: backups/에서 읽은 파일들
    @returns: 오래된 것부터 놓은 백업 파일들
    """
    named = [item for item in objects if backup_created_at(item.key.name) is not None]
    return sorted(named, key=lambda item: item.key.name)


async def _read_chunks(path: Path) -> AsyncIterator[bytes]:
    """파일을 조각으로 읽습니다."""
    source = await asyncio.to_thread(path.open, "rb")
    try:
        while chunk := await asyncio.to_thread(source.read, _CHUNK_BYTES):
            yield chunk
    finally:
        await asyncio.to_thread(source.close)


class BackupHandler:
    """
    백업 작업의 처리기.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터
    @param dumper: DB를 떠 내는 어댑터
    @param keep: 남겨 둘 백업 파일의 수
    @param timezone: 사용자가 있는 곳의 시간대 이름. 주면 파일 이름에 그곳의 시각을 적습니다.
    @param now: 지금 시각(UTC)을 주는 함수
    """

    kind = JobKind.BACKUP

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: BackupStorage,
        dumper: DatabaseDumper,
        keep: int,
        timezone: str | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._timezone = timezone
        self._session_factory = session_factory
        self._storage = storage
        self._dumper = dumper
        self._keep = keep
        self._now = now

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        """
        백업 파일 하나를 만듭니다.

        @param job: 작업의 손잡이
        @returns: 만든 파일의 저장 키와 크기, 넣은 파일의 수, 지운 오래된 백업의 수
        @raises JobError: DB를 떠 내지 못했거나 파일을 쓰지 못했을 때
        """
        created_at = self._now()
        key = backup_file_key(created_at, self._timezone)
        with tempfile.TemporaryDirectory(prefix="friday-backup-") as folder_name:
            folder = Path(folder_name)

            # 1) DB 전체를 파일로 떠 냅니다.
            await self._enter(job, BackupStep.DUMP)
            dump_path = folder / DATABASE_FILE
            try:
                await self._dumper.dump(dump_path)
            except DatabaseDumpError as error:
                raise JobError(_DUMP_FAILED_CODE, error.detail) from error
            async with session_scope(self._session_factory) as session:
                revisions = await SchemaRepository(session).revisions()

            # 2) 사용자가 만든 파일을 모읍니다.
            await self._enter(job, BackupStep.COLLECT)
            sources = await self._collect_sources()

            # 3) zip 하나로 묶어 Data Storage에 둡니다.
            await self._enter(job, BackupStep.WRITE)
            archive_path = folder / _ARCHIVE_NAME
            try:
                manifest = await asyncio.to_thread(
                    write_archive,
                    archive_path,
                    database_dump=dump_path,
                    files=sources,
                    revisions=revisions,
                    created_at=created_at,
                )
                stored = await self._storage.write_stream(key, _read_chunks(archive_path))
            except OSError as error:
                raise JobError(_WRITE_FAILED_CODE, "백업 파일을 쓰지 못했습니다") from error

        # 4) 정해 둔 수보다 많으면 오래된 백업부터 지웁니다.
        await self._enter(job, BackupStep.PRUNE)
        removed = await self._prune()

        logger.info(
            "백업을 만들었습니다: %s, 파일 %d개, 오래된 백업 %d개 지움",
            key,
            len(manifest.files),
            removed,
        )
        return {
            "key": str(key),
            "size_bytes": stored.size_bytes,
            "files": len(manifest.files),
            "removed": removed,
        }

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """
        끝까지 하지 못했을 때의 뒷정리. 임시 폴더에서만 만들었으므로 치울 것이 없습니다.

        @param job: 작업의 손잡이
        @param status: 끝난 상태(실패, 취소)
        @param error_code: 실패한 이유의 부호
        """
        logger.warning("백업이 끝까지 가지 못했습니다: %s (%s)", status.value, error_code)

    @staticmethod
    async def _enter(job: JobContext, step: BackupStep) -> None:
        await job.enter_step(step.value, progress=_STEP_PROGRESS[step])

    async def _collect_sources(self) -> list[SourceFile]:
        """백업에 넣을 종류의 파일을 모두 모읍니다."""
        sources: list[SourceFile] = []
        for kind in BACKED_UP_STORAGE_KINDS:
            for stored in await self._storage.list_objects(kind):
                path = self._storage.local_path(stored.key)
                sources.append(SourceFile(key=str(stored.key), path=path))
        return sources

    async def _prune(self) -> int:
        """남겨 둘 수를 넘는 오래된 백업을 지우고, 지운 수를 돌려줍니다."""
        backups = backup_objects(await self._storage.list_objects(BACKUP_KIND))
        extra = backups[: max(0, len(backups) - self._keep)]
        for stored in extra:
            await self._storage.delete(stored.key)
        return len(extra)
