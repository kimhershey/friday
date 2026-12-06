"""
@file test_job_reports.py
@description 끝난 작업을 말로 알릴 글을 고르고 모으는 서비스를 확인합니다(AG-06, VR-12).
@module backend.tests.test_job_reports
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.services import job_phrases
from backend.app.services.backup_service import BackupService
from backend.app.services.job_phrases import finished_notice
from backend.app.services.job_report_service import JobReportService
from backend.tests.report_fakes import forget_reports
from shared.config.settings import BackupSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.backup import REQUESTED_BY_USER_PAYLOAD_KEY
from shared.domain.jobs import JobKind, JobStatus

_BY_USER = {REQUESTED_BY_USER_PAYLOAD_KEY: True}


# ── 알릴 글 고르기 ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("kind", "status", "payload", "expected"),
    [
        (JobKind.MODEL_IMPORT, JobStatus.SUCCEEDED, {}, job_phrases.NOTICE_IMPORT_DONE),
        (JobKind.MODEL_IMPORT, JobStatus.FAILED, {}, job_phrases.NOTICE_IMPORT_FAILED),
        (JobKind.DATASET_EXPORT, JobStatus.SUCCEEDED, {}, job_phrases.NOTICE_EXPORT_DONE),
        (JobKind.DATASET_EXPORT, JobStatus.FAILED, {}, job_phrases.NOTICE_EXPORT_FAILED),
        (JobKind.MODEL_EVAL, JobStatus.SUCCEEDED, {}, job_phrases.NOTICE_EVAL_DONE),
        (JobKind.MODEL_EVAL, JobStatus.FAILED, {}, job_phrases.NOTICE_EVAL_FAILED),
        (JobKind.BACKUP, JobStatus.SUCCEEDED, _BY_USER, job_phrases.NOTICE_BACKUP_DONE),
        (JobKind.BACKUP, JobStatus.FAILED, _BY_USER, job_phrases.NOTICE_BACKUP_FAILED),
        # 스스로 돈 백업은 실패했을 때만 알립니다.
        (JobKind.BACKUP, JobStatus.SUCCEEDED, {}, None),
        (JobKind.BACKUP, JobStatus.FAILED, {}, job_phrases.NOTICE_BACKUP_FAILED),
        # 자동 점수는 조용히 돕니다.
        (JobKind.AUTO_SCORE, JobStatus.SUCCEEDED, {}, None),
        (JobKind.AUTO_SCORE, JobStatus.FAILED, {}, None),
        # 취소한 작업은 사용자가 이미 압니다.
        (JobKind.MODEL_IMPORT, JobStatus.CANCELLED, {}, None),
        (JobKind.BACKUP, JobStatus.CANCELLED, _BY_USER, None),
    ],
)
def test_the_notice_follows_the_kind_and_how_it_ended(
    kind: JobKind, status: JobStatus, payload: dict[str, Any], expected: str | None
) -> None:
    assert finished_notice(kind, status, payload) == expected


def test_every_job_notice_is_prepared_ahead() -> None:
    spoken = {
        finished_notice(kind, status, _BY_USER)
        for kind in JobKind
        for status in (JobStatus.SUCCEEDED, JobStatus.FAILED)
    }
    spoken.discard(None)

    assert spoken == set(job_phrases.FIXED_NOTICES)
    assert len(job_phrases.FIXED_NOTICES) == len(set(job_phrases.FIXED_NOTICES))


# ── 끝난 작업 모으기 ────────────────────────────────────────


@pytest.fixture
async def factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    """다른 테스트가 남긴 끝난 작업을 알린 것으로 적어 둔 세션 공장. 끝나면 넣은 작업을 지웁니다."""
    session_factory = create_session_factory(db_engine)
    await forget_reports(session_factory)
    started_at = datetime.now(UTC) - timedelta(seconds=5)
    yield session_factory
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow).where(JobRow.created_at >= started_at))


async def _finished_job(
    factory: SessionFactory,
    kind: JobKind,
    status: JobStatus,
    payload: dict[str, Any] | None = None,
) -> uuid.UUID:
    """끝난 작업 하나를 넣습니다."""
    async with session_scope(factory) as session:
        jobs = JobsRepository(session)
        job = await jobs.create(kind, payload or {})
        await jobs.finish(job.id, status)
        return job.id


async def _reported_at(factory: SessionFactory, job_id: uuid.UUID) -> datetime | None:
    async with session_scope(factory) as session:
        job = await JobsRepository(session).get(job_id)
        assert job is not None
        return job.reported_at


@pytest.mark.db
async def test_a_finished_job_is_reported_once(factory: SessionFactory) -> None:
    job_id = await _finished_job(factory, JobKind.MODEL_IMPORT, JobStatus.SUCCEEDED)
    service = JobReportService(session_factory=factory)

    assert await service.collect() == [job_phrases.NOTICE_IMPORT_DONE]
    assert await _reported_at(factory, job_id) is not None
    assert await service.collect() == []


@pytest.mark.db
async def test_jobs_are_reported_in_the_order_they_finished(factory: SessionFactory) -> None:
    await _finished_job(factory, JobKind.MODEL_EVAL, JobStatus.FAILED)
    await _finished_job(factory, JobKind.BACKUP, JobStatus.SUCCEEDED, _BY_USER)

    notices = await JobReportService(session_factory=factory).collect()

    assert notices == [job_phrases.NOTICE_EVAL_FAILED, job_phrases.NOTICE_BACKUP_DONE]


@pytest.mark.db
async def test_quiet_jobs_are_marked_without_a_notice(factory: SessionFactory) -> None:
    own_backup = await _finished_job(factory, JobKind.BACKUP, JobStatus.SUCCEEDED)
    cancelled = await _finished_job(factory, JobKind.DATASET_EXPORT, JobStatus.CANCELLED)

    assert await JobReportService(session_factory=factory).collect() == []
    assert await _reported_at(factory, own_backup) is not None
    assert await _reported_at(factory, cancelled) is not None


@pytest.mark.db
async def test_a_job_still_running_is_left_alone(factory: SessionFactory) -> None:
    async with session_scope(factory) as session:
        job_id = (await JobsRepository(session).create(JobKind.MODEL_IMPORT, {})).id

    assert await JobReportService(session_factory=factory).collect() == []
    assert await _reported_at(factory, job_id) is None

    # 끝나면 그때 알립니다.
    async with session_scope(factory) as session:
        await JobsRepository(session).finish(job_id, JobStatus.FAILED, error_code="download_failed")
    service = JobReportService(session_factory=factory)
    assert await service.collect() == [job_phrases.NOTICE_IMPORT_FAILED]


@pytest.mark.db
async def test_a_job_seen_too_late_is_not_spoken(factory: SessionFactory) -> None:
    job_id = await _finished_job(factory, JobKind.MODEL_IMPORT, JobStatus.SUCCEEDED)
    later = datetime.now(UTC) + timedelta(hours=13)

    assert await JobReportService(session_factory=factory, now=lambda: later).collect() == []
    assert await _reported_at(factory, job_id) == later


@pytest.mark.db
async def test_a_job_of_an_unknown_kind_is_skipped(factory: SessionFactory) -> None:
    job_id = await _finished_job(factory, JobKind.MODEL_IMPORT, JobStatus.SUCCEEDED)
    async with session_scope(factory) as session:
        job = await JobsRepository(session).get(job_id)
        assert job is not None
        job.kind = "from_a_newer_version"

    assert await JobReportService(session_factory=factory).collect() == []
    assert await _reported_at(factory, job_id) is not None


@pytest.mark.db
async def test_a_backup_asked_by_the_user_is_marked(factory: SessionFactory) -> None:
    # 다른 테스트가 남긴 끝나지 않은 백업이 있으면 새로 넣지 못하므로 먼저 치웁니다.
    async with session_scope(factory) as session:
        for job in await JobsRepository(session).list_unfinished(JobKind.BACKUP):
            await JobsRepository(session).finish(job.id, JobStatus.CANCELLED)
    await forget_reports(factory)

    backups = BackupService(session_factory=factory, files=None, settings=BackupSettings())
    await backups.request_backup()

    async with session_scope(factory) as session:
        jobs = await JobsRepository(session).list_unfinished(JobKind.BACKUP)
        assert [job.payload for job in jobs] == [_BY_USER]
        await JobsRepository(session).finish(jobs[0].id, JobStatus.SUCCEEDED)
    service = JobReportService(session_factory=factory)
    assert await service.collect() == [job_phrases.NOTICE_BACKUP_DONE]
