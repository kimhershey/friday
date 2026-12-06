"""
@file backup_service.py
@description service 계층(SVC-JOB-05) — 백업의 지금 상태, 자동 백업의 주기 바꾸기, "지금 백업" 요청입니다(NF-19).
@module backend.app.services.backup_service

백업을 만드는 일은 오래 걸릴 수 있어 여기서 하지 않고 작업(Job)으로 등록합니다(규칙 4).
작업 실행기가 DB를 떠 내고 파일을 묶어 Data Storage의 backups/에 둡니다.
되살리는 일은 프라이데이를 멈춘 뒤 복원 명령으로 합니다. 돌고 있는 DB를 여기서 바꾸지 않습니다.
"""

from typing import Protocol

from backend.app.core.errors import ApiError
from backend.app.schemas.backups import BackupFileView, BackupOverview, BackupSettingsBody
from shared.config.settings import BackupSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.backup import (
    BACKUP_KIND,
    REQUESTED_BY_USER_PAYLOAD_KEY,
    SCHEDULE_SETTING_KEY,
    backup_created_at,
    parse_schedule,
)
from shared.domain.jobs import JobKind, JobStatus
from shared.ports.data_storage import ListableStorage, LocalPathStorage
from shared.storage.keys import StorageKey

# 폴더를 풀 때만 쓰는 이름. 이 이름의 파일을 만들지는 않습니다.
_ANY_FILE_NAME = "any"


class BackupFiles(ListableStorage, LocalPathStorage, Protocol):
    """백업 파일을 훑고 놓인 폴더를 알려 주는 저장소."""


class BackupService:
    """
    백업 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param files: 백업 파일을 훑을 수 있는 Data Storage. 없으면 파일 목록과 폴더는 비어 보입니다.
    @param settings: 자동 백업을 하는 시와 남겨 두는 수(환경변수에서 읽은 값)
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        files: BackupFiles | None,
        settings: BackupSettings,
    ) -> None:
        self._session_factory = session_factory
        self._files = files
        self._settings = settings

    async def overview(self) -> BackupOverview:
        """백업의 지금 상태를 내줍니다."""
        files = await self._list_files()
        async with session_scope(self._session_factory) as session:
            schedule = parse_schedule(await SettingsRepository(session).get(SCHEDULE_SETTING_KEY))
            jobs = JobsRepository(session)
            is_running = bool(await jobs.list_unfinished(JobKind.BACKUP))
            recent = await jobs.list_recent(kind=JobKind.BACKUP, limit=1)

        # 가장 나중의 백업이 실패로 끝났을 때만 이유를 보입니다.
        last_error: str | None = None
        if recent and recent[0].status == JobStatus.FAILED.value:
            last_error = recent[0].error_code

        return BackupOverview(
            schedule=schedule,
            hour=self._settings.hour,
            keep=self._settings.keep,
            last_backup_at=files[0].created_at if files else None,
            is_running=is_running,
            last_error=last_error,
            folder=self._folder(),
            files=files,
        )

    async def update_settings(self, body: BackupSettingsBody) -> BackupOverview:
        """
        자동 백업의 주기를 바꿉니다.

        @param body: 새 주기
        @returns: 바꾼 뒤의 상태
        """
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(SCHEDULE_SETTING_KEY, body.schedule.value)
        return await self.overview()

    async def request_backup(self) -> BackupOverview:
        """
        백업 작업을 큐에 넣습니다.

        @returns: 넣은 뒤의 상태
        @raises ApiError: 만드는 중인 백업이 있을 때(409)
        """
        async with session_scope(self._session_factory) as session:
            jobs = JobsRepository(session)
            if await jobs.list_unfinished(JobKind.BACKUP):
                raise ApiError(409, "backup_in_progress", "만드는 중인 백업이 있습니다")
            await jobs.create(JobKind.BACKUP, {REQUESTED_BY_USER_PAYLOAD_KEY: True})
        return await self.overview()

    async def _list_files(self) -> list[BackupFileView]:
        """백업 파일을 새것부터 내줍니다. 이름이 백업 파일의 규칙에 맞는 것만 셉니다."""
        if self._files is None:
            return []
        views: list[BackupFileView] = []
        for stored in await self._files.list_objects(BACKUP_KIND):
            created_at = backup_created_at(stored.key.name)
            if created_at is None:
                continue
            views.append(
                BackupFileView(
                    name=stored.key.name, created_at=created_at, size_bytes=stored.size_bytes
                )
            )
        return sorted(views, key=lambda view: view.created_at, reverse=True)

    def _folder(self) -> str | None:
        """백업 파일이 놓이는 폴더를 보여 줄 글로 풉니다."""
        if self._files is None:
            return None
        any_file = self._files.local_path(StorageKey(kind=BACKUP_KIND, name=_ANY_FILE_NAME))
        return str(any_file.parent)
