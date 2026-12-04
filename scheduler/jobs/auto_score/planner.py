"""
@file planner.py
@description 자동 점수(SCH-JOBS) — 쉬는 시간인지 살펴, 점수를 매길 답이 있으면 자동 점수 작업을 큐에 넣습니다(TR-10).
@module scheduler.jobs.auto_score.planner

쉬는 시간은 마지막 대화 뒤로 정해 둔 시간만큼 조용한 때입니다. 점수를 매기는 일은 여기서 하지 않고
작업으로 넣어, 작업 큐가 다른 긴 작업과 겹치지 않게 하나씩 처리합니다. 앞선 작업이 아무것도
하지 못했으면(추론 서버가 답하지 않는 때 등) 같은 시간만큼 기다린 뒤에 다시 넣습니다.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from scheduler.jobs.auto_score.handler import (
    ChatServers,
    judge_server_is_ready,
    reads_collection,
    reads_judge_enabled,
)
from shared.config.settings import AutoScoreSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.auto_score_read_repository import AutoScoreReadRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.jobs import JobKind, JobStatus

logger = logging.getLogger(__name__)

_PROGRESS_KEYS = ("scored", "judged", "unreadable")


def _made_progress(job: JobRow) -> bool:
    """끝난 작업이 답을 하나라도 처리했는지 봅니다."""
    if job.status != JobStatus.SUCCEEDED.value or not isinstance(job.result, dict):
        return False
    counts = [job.result.get(key) for key in _PROGRESS_KEYS]
    return any(isinstance(count, int) and count > 0 for count in counts)


class AutoScorePlanner:
    """
    자동 점수 작업을 쉬는 시간에 넣는 일.

    @param session_factory: DB 세션을 만드는 공장
    @param servers: 띄워 둔 추론 서버의 상태를 알려 주는 GPU 관리자
    @param settings: 살피는 간격과 쉬는 시간으로 치는 기준
    @param collection_default: 사용자가 정한 적이 없을 때 학습 데이터를 모을지(환경변수에서 읽은 값)
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        servers: ChatServers,
        settings: AutoScoreSettings,
        collection_default: bool,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._servers = servers
        self._settings = settings
        self._collection_default = collection_default
        self._now = now

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 간격마다 살핍니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        logger.info("자동 점수 살피기 시작: %.0f초마다", self._settings.tick_seconds)
        while not stop_event.is_set():
            try:
                await self.tick()
            except Exception:
                logger.exception("자동 점수 작업을 넣을지 살피다 오류가 났습니다")
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._settings.tick_seconds):
                    await stop_event.wait()

    async def tick(self) -> uuid.UUID | None:
        """
        쉬는 시간이고 점수를 매길 답이 있으면 작업 하나를 큐에 넣습니다.

        @returns: 넣은 작업의 번호. 넣지 않았으면 None
        """
        now = self._now()
        quiet = timedelta(seconds=self._settings.quiet_seconds)
        async with session_scope(self._session_factory) as session:
            # 1) 수집을 꺼 두었으면 매기지 않습니다(TR-13).
            if not await reads_collection(session, default=self._collection_default):
                return None

            # 2) 대화가 오가는 중이면 기다립니다.
            reader = AutoScoreReadRepository(session)
            latest_message_at = await reader.latest_message_at()
            if latest_message_at is None or now - latest_message_at < quiet:
                return None

            # 3) 앞선 작업이 아직 있거나, 아무것도 하지 못하고 방금 끝났으면 기다립니다.
            jobs = JobsRepository(session)
            if await jobs.list_unfinished(JobKind.AUTO_SCORE):
                return None
            recent = await jobs.list_recent(kind=JobKind.AUTO_SCORE, limit=1)
            if recent and not _made_progress(recent[0]):
                finished_at = recent[0].finished_at
                if finished_at is not None and now - finished_at < quiet:
                    return None

            # 4) 점수를 매길 답이 있는지 봅니다.
            settled_before = now - timedelta(seconds=self._settings.reask_seconds)
            has_work = await reader.count_unscored(before=settled_before) > 0
            if not has_work:
                can_judge = await reads_judge_enabled(session) and judge_server_is_ready(
                    self._servers
                )
                has_work = can_judge and await reader.count_unjudged() > 0
            if not has_work:
                return None

            job = await jobs.create(JobKind.AUTO_SCORE, {})
            return job.id
