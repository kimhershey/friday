"""
@file planner.py
@description 백업(SCH-JOBS) — 자동 백업을 할 때가 됐는지 살펴 백업 작업을 큐에 넣습니다(NF-19).
@module scheduler.jobs.backup.planner

주기는 화면의 설정(매일, 매주 일요일, 끔)을 읽습니다. PC가 꺼져 있어 놓친 백업은 켜진 뒤에 합니다.
백업이 실패했으면 한 시간 뒤에 다시 해 봅니다.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from scheduler.jobs.backup.handler import backup_objects
from shared.config.settings import BackupSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.backup import (
    BACKUP_KIND,
    SCHEDULE_SETTING_KEY,
    backup_created_at,
    is_backup_due,
    parse_schedule,
)
from shared.domain.jobs import JobKind, JobStatus
from shared.ports.data_storage import ListableStorage

logger = logging.getLogger(__name__)

_RETRY_AFTER = timedelta(hours=1)


class BackupPlanner:
    """
    자동 백업 작업을 때맞춰 넣는 일.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: 백업 파일을 훑을 수 있는 Data Storage
    @param settings: 백업하는 시와 살피는 간격
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: ListableStorage,
        settings: BackupSettings,
        timezone: str,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._settings = settings
        self._zone = ZoneInfo(timezone)
        self._now = now

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 간격마다 살핍니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        logger.info("자동 백업 살피기 시작: %.0f초마다", self._settings.tick_seconds)
        while not stop_event.is_set():
            try:
                await self.tick()
            except Exception:
                logger.exception("백업 작업을 넣을지 살피다 오류가 났습니다")
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._settings.tick_seconds):
                    await stop_event.wait()

    async def tick(self) -> uuid.UUID | None:
        """
        자동 백업을 할 때가 됐으면 작업 하나를 큐에 넣습니다.

        @returns: 넣은 작업의 번호. 넣지 않았으면 None
        """
        now = self._now()

        # 1) 가장 나중의 백업 시각을 파일 이름에서 읽습니다.
        backups = backup_objects(await self._storage.list_objects(BACKUP_KIND))
        last_backup_at = backup_created_at(backups[-1].key.name) if backups else None

        async with session_scope(self._session_factory) as session:
            # 2) 주기를 읽어 때가 됐는지 봅니다.
            schedule = parse_schedule(await SettingsRepository(session).get(SCHEDULE_SETTING_KEY))
            is_due = is_backup_due(
                schedule,
                last_backup_at=last_backup_at,
                now_local=now.astimezone(self._zone),
                hour=self._settings.hour,
            )
            if not is_due:
                return None

            # 3) 앞선 백업이 아직 있거나, 방금 실패했으면 기다립니다.
            jobs = JobsRepository(session)
            if await jobs.list_unfinished(JobKind.BACKUP):
                return None
            recent = await jobs.list_recent(kind=JobKind.BACKUP, limit=1)
            if recent and recent[0].status == JobStatus.FAILED.value:
                finished_at = recent[0].finished_at
                if finished_at is not None and now - finished_at < _RETRY_AFTER:
                    return None

            job = await jobs.create(JobKind.BACKUP, {})
            return job.id
