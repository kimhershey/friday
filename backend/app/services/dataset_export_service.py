"""
@file dataset_export_service.py
@description service 계층(SVC-FB-09) — 학습 데이터 묶음의 목록, 만들기 요청, 취소, 지우기입니다(TR-01, TR-06).
@module backend.app.services.dataset_export_service

묶음을 만드는 일은 오래 걸릴 수 있어 여기서 하지 않고 작업(Job)으로 등록합니다(규칙 4).
작업 실행기가 파일을 만들어 Data Storage에 두고 목록에 표본 수와 체크섬을 적습니다.
묶음은 이 PC 밖으로 보내지 않습니다(NF-06). 옮기는 일은 사용자가 직접 합니다.
"""

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from backend.app.core.errors import ApiError
from backend.app.schemas.dataset_exports import (
    DatasetExportListView,
    DatasetExportView,
    ExportFileView,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository
from shared.db.repositories.export_read_repository import ExportReadRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.tables.feedback import DatasetExportRow
from shared.db.tables.jobs import JobRow
from shared.domain.datasets import (
    DATASET_DATA_FILES,
    EXPORT_ID_PAYLOAD_KEY,
    MANIFEST_FILE,
    DatasetExportStatus,
    DatasetExportStep,
)
from shared.domain.jobs import FINISHED_JOB_STATUSES, JobKind, JobStatus
from shared.ports.data_storage import DataStorage, LocalPathStorage
from shared.storage.keys import dataset_export_key

_CANCELLED_CODE = "export_cancelled"
_STEPS = {step.value: step for step in DatasetExportStep}


def _not_found() -> ApiError:
    return ApiError(404, "dataset_export_not_found", "묶음을 찾을 수 없습니다")


def _in_progress() -> ApiError:
    return ApiError(409, "export_in_progress", "만드는 중인 묶음이 있습니다")


class DatasetExportService:
    """
    학습 데이터 묶음 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터. 묶음을 지울 때 파일을 지웁니다.
    @param local_paths: 저장 키를 이 PC의 폴더로 풀어 주는 구현. 화면에 폴더를 보여 줄 때만 씁니다.
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: DataStorage,
        local_paths: LocalPathStorage | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._local_paths = local_paths
        self._now = now

    async def list_exports(self) -> DatasetExportListView:
        """묶음의 목록과 다음에 만들 버전을 내줍니다."""
        async with session_scope(self._session_factory) as session:
            exports = DatasetExportRepository(session)
            jobs = JobsRepository(session)
            rows = await exports.list_all()
            items = [self._view(row, await self._job_of(jobs, row)) for row in rows]
            next_version = await exports.next_version()
        is_building = any(item.status is DatasetExportStatus.BUILDING for item in items)
        return DatasetExportListView(
            items=items, next_version=next_version, is_building=is_building
        )

    async def create(self) -> DatasetExportView:
        """
        새 묶음을 등록하고 만드는 작업을 큐에 넣습니다.

        @returns: 만드는 중인 묶음
        @raises ApiError: 만드는 중인 묶음이 있거나(409) 확정한 표본이 없을 때(409)
        """
        async with session_scope(self._session_factory) as session:
            exports = DatasetExportRepository(session)
            if await exports.has_building():
                raise _in_progress()
            if await ExportReadRepository(session).count_confirmed() == 0:
                raise ApiError(409, "export_no_samples", "묶음에 넣을 확정 표본이 없습니다")

            # 묶음과 작업을 한 트랜잭션에 넣어, 하나만 남는 일이 없게 합니다.
            row = await exports.create()
            job = await JobsRepository(session).create(
                JobKind.DATASET_EXPORT, {EXPORT_ID_PAYLOAD_KEY: str(row.id)}
            )
            await exports.set_job(row.id, job.id)
            await session.refresh(row)
            return self._view(row, job)

    async def cancel(self, export_id: uuid.UUID) -> DatasetExportView:
        """
        만드는 중인 묶음을 멈춥니다. 기다리던 작업은 바로, 실행 중인 작업은 다음 단계에서 멈춥니다.

        @raises ApiError: 없는 묶음(404)
        """
        async with session_scope(self._session_factory) as session:
            exports = DatasetExportRepository(session)
            jobs = JobsRepository(session)
            row = await exports.get(export_id)
            if row is None:
                raise _not_found()
            if row.status != DatasetExportStatus.BUILDING.value:
                return self._view(row, None)

            job = await self._job_of(jobs, row)
            if job is not None:
                await jobs.request_cancel(job.id)
                await session.refresh(job)
            # 작업이 이미 끝났거나 아무도 집어 가지 않았으면, 뒷정리할 처리기가 없으므로 여기서 실패로 적습니다.
            if job is None or JobStatus(job.status) in FINISHED_JOB_STATUSES:
                await exports.mark_failed(export_id, _CANCELLED_CODE, finished_at=self._now())
                await session.refresh(row)
            return self._view(row, job)

    async def cancel_job(self, payload: Mapping[str, object]) -> None:
        """
        작업 창에서 묶음 만들기 작업을 취소할 때, 그 작업이 만들던 묶음을 멈춥니다.
        학습 데이터 창의 취소와 같은 길이라 묶음의 목록에도 취소로 남습니다.

        @param payload: 작업에 넘긴 값(만들던 묶음의 번호가 들어 있음)
        """
        raw = payload.get(EXPORT_ID_PAYLOAD_KEY)
        try:
            export_id = uuid.UUID(str(raw))
        except ValueError:
            return
        try:
            await self.cancel(export_id)
        except ApiError:
            # 묶음이 이미 지워졌으면 목록에서 고칠 것이 없습니다.
            return

    async def delete(self, export_id: uuid.UUID) -> None:
        """
        묶음을 지웁니다. 파일을 먼저 지우고 목록에서 뺍니다.

        @raises ApiError: 없는 묶음(404)이거나 만드는 중일 때(409)
        """
        async with session_scope(self._session_factory) as session:
            row = await DatasetExportRepository(session).get(export_id)
            if row is None:
                raise _not_found()
            if row.status == DatasetExportStatus.BUILDING.value:
                raise _in_progress()
            version = row.version

        # 파일 지우기는 여러 번 해도 같은 결과라, 목록보다 먼저 지웁니다.
        for name in (*DATASET_DATA_FILES, MANIFEST_FILE):
            await self._storage.delete(dataset_export_key(version, name))

        async with session_scope(self._session_factory) as session:
            await DatasetExportRepository(session).delete(export_id)

    @staticmethod
    async def _job_of(jobs: JobsRepository, row: DatasetExportRow) -> JobRow | None:
        """만드는 중인 묶음의 작업을 읽습니다. 끝난 묶음은 읽지 않습니다."""
        if row.status != DatasetExportStatus.BUILDING.value or row.job_id is None:
            return None
        return await jobs.get(row.job_id)

    def _view(self, row: DatasetExportRow, job: JobRow | None) -> DatasetExportView:
        """목록의 줄을 화면용으로 바꿉니다."""
        files = [
            ExportFileView(
                name=str(item["name"]),
                size_bytes=int(item["size_bytes"]),
                sha256=str(item["sha256"]),
            )
            for item in row.files
        ]
        is_building = row.status == DatasetExportStatus.BUILDING.value
        return DatasetExportView(
            id=row.id,
            version=row.version,
            status=DatasetExportStatus(row.status),
            sample_count=row.sample_count,
            mask_count=row.mask_count,
            files=files,
            total_bytes=sum(file.size_bytes for file in files),
            checksum=row.checksum,
            error_code=row.error_code,
            step=_STEPS.get(job.step or "") if job is not None and is_building else None,
            progress=job.progress if job is not None and is_building else None,
            folder=self._folder_of(row),
            created_at=row.created_at,
            finished_at=row.finished_at,
        )

    def _folder_of(self, row: DatasetExportRow) -> str | None:
        """다 만든 묶음이 놓인 폴더를 풉니다. 이 PC의 디스크에 두는 저장소가 아니면 None입니다."""
        if self._local_paths is None or row.status != DatasetExportStatus.READY.value:
            return None
        manifest = self._local_paths.local_path(dataset_export_key(row.version, MANIFEST_FILE))
        return str(manifest.parent)
