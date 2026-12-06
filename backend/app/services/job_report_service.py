"""
@file job_report_service.py
@description service 계층(SVC-JOB) — 작업 실행기가 끝낸 작업을 찾아, 말로 알릴 글을 내줍니다(AG-06, VR-12).
@module backend.app.services.job_report_service

작업은 작업 실행기가 돌리고 끝난 상태를 작업 표에 적습니다(규칙 4). 여기서는 끝났지만 아직 살피지 않은
작업을 읽어 "알린 시각"을 적고, 알릴 글을 돌려줍니다. 말하는 일은 알림 서비스가 맡아, 듣거나 답하는
중이면 끝난 뒤에 말합니다.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from backend.app.services.job_phrases import finished_notice
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.jobs import JobKind, JobStatus

logger = logging.getLogger(__name__)

# 끝난 지 이만큼 지난 작업은 말하지 않습니다(백엔드가 오래 내려가 있다 늦게 본 것). 작업 창에는 남습니다.
_FRESH = timedelta(hours=12)


def _notice_of(row: JobRow) -> str | None:
    """작업 하나를 알리는 글을 고릅니다. 모르는 종류나 상태면 알리지 않습니다."""
    try:
        kind = JobKind(row.kind)
        status = JobStatus(row.status)
    except ValueError:
        return None
    return finished_notice(kind, status, row.payload)


class JobReportService:
    """끝난 작업의 보고를 모으는 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
        """
        self._session_factory = session_factory
        self._now = now

    async def collect(self) -> list[str]:
        """
        새로 끝난 작업을 살핀 것으로 적고, 말로 알릴 글을 먼저 끝난 것부터 내줍니다.

        @returns: 알릴 글. 알릴 것이 없으면 빈 목록
        """
        now = self._now()
        notices: list[str] = []
        async with session_scope(self._session_factory) as session:
            rows = await JobsRepository(session).claim_unreported_finished()
            for row in rows:
                # 적은 뒤에 말합니다. 말하다 끊겨도 같은 작업을 다시 살피지 않습니다.
                row.reported_at = now
                is_stale = row.finished_at is None or now - row.finished_at > _FRESH
                if is_stale:
                    continue
                notice = _notice_of(row)
                if notice is not None:
                    notices.append(notice)
        if notices:
            logger.info("끝난 작업 %d건을 말로 알립니다", len(notices))
        return notices
