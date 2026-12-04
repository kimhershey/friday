"""
@file dataset_export_repository.py
@description DB(CMN-DB-14) — 학습 데이터 묶음의 목록 저장소. dataset_exports와 dataset_export_items에 닿는 코드는 여기에만 둡니다(TR-01).
@module shared.db.repositories.dataset_export_repository

백엔드는 묶음을 등록하고 목록을 내주며 지우고, 작업 실행기는 다 만든 묶음의 표본 수와 체크섬을 적습니다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.feedback import DatasetExportItemRow, DatasetExportRow
from shared.domain.datasets import DatasetExportStatus

_LAST_VERSION = text(
    "SELECT pg_sequence_last_value(pg_get_serial_sequence('dataset_exports', 'version')::regclass)"
)


@dataclass(frozen=True)
class ExportItem:
    """
    묶음에 든 표본 하나.

    @param sample_id: 표본의 번호
    @param message_id: 답(assistant 메시지)의 번호
    @param pair_hash: 가린 뒤의 질문과 답의 해시
    @param mask_count: 이 표본에서 가린 곳의 수
    """

    sample_id: uuid.UUID
    message_id: uuid.UUID
    pair_hash: str
    mask_count: int


class DatasetExportRepository:
    """학습 데이터 묶음 목록의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self) -> DatasetExportRow:
        """
        만드는 중인 묶음 하나를 등록합니다. 버전은 DB가 차례로 매깁니다.
        추출 기준은 작업 실행기가 다 만든 뒤에 적습니다.

        @returns: 등록한 묶음(버전이 채워져 있음)
        """
        row = DatasetExportRow(status=DatasetExportStatus.BUILDING.value, criteria={})
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def get(self, export_id: uuid.UUID) -> DatasetExportRow | None:
        """묶음 하나를 읽습니다."""
        return await self._session.get(DatasetExportRow, export_id)

    async def list_all(self) -> Sequence[DatasetExportRow]:
        """묶음을 새 버전부터 내줍니다."""
        statement = select(DatasetExportRow).order_by(DatasetExportRow.version.desc())
        return (await self._session.execute(statement)).scalars().all()

    async def has_building(self) -> bool:
        """만드는 중인 묶음이 있는지 봅니다."""
        statement = (
            select(func.count())
            .select_from(DatasetExportRow)
            .where(DatasetExportRow.status == DatasetExportStatus.BUILDING.value)
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count > 0

    async def next_version(self) -> int:
        """
        다음에 만들 묶음이 받을 버전을 내줍니다. 지운 묶음의 번호는 다시 쓰지 않습니다.

        @returns: 다음 버전(1부터)
        """
        last: int | None = (await self._session.execute(_LAST_VERSION)).scalar_one()
        return (last or 0) + 1

    async def set_job(self, export_id: uuid.UUID, job_id: uuid.UUID) -> None:
        """묶음을 만드는 작업의 번호를 적습니다."""
        await self._session.execute(
            update(DatasetExportRow).where(DatasetExportRow.id == export_id).values(job_id=job_id)
        )

    async def mark_ready(
        self,
        export_id: uuid.UUID,
        *,
        criteria: dict[str, Any],
        sample_count: int,
        mask_count: int,
        mask_counts: dict[str, int],
        files: list[dict[str, Any]],
        checksum: str,
        finished_at: datetime,
    ) -> None:
        """
        다 만든 묶음에 추출 기준, 표본 수, 가린 곳의 수, 파일의 목록과 체크섬을 적습니다.

        @param criteria: 묶음을 만들 때 실제로 쓴 추출 기준
        @param files: 파일의 목록(이름, 크기, sha256)
        @param checksum: 묶음 전체의 체크섬
        """
        await self._session.execute(
            update(DatasetExportRow)
            .where(DatasetExportRow.id == export_id)
            .values(
                status=DatasetExportStatus.READY.value,
                criteria=criteria,
                sample_count=sample_count,
                mask_count=mask_count,
                mask_counts=mask_counts,
                files=files,
                checksum=checksum,
                error_code=None,
                finished_at=finished_at,
            )
        )

    async def mark_failed(
        self, export_id: uuid.UUID, error_code: str, *, finished_at: datetime
    ) -> bool:
        """
        끝까지 만들지 못한 묶음을 실패로 적습니다. 이미 다 만든 묶음은 건드리지 않습니다.

        @returns: 실패로 바꿨으면 True
        """
        result = await self._session.execute(
            update(DatasetExportRow)
            .where(
                DatasetExportRow.id == export_id,
                DatasetExportRow.status != DatasetExportStatus.READY.value,
            )
            .values(
                status=DatasetExportStatus.FAILED.value,
                error_code=error_code,
                finished_at=finished_at,
            )
            .returning(DatasetExportRow.id)
        )
        return result.scalar_one_or_none() is not None

    async def replace_items(self, export_id: uuid.UUID, items: Sequence[ExportItem]) -> None:
        """
        묶음에 든 표본의 목록을 새로 적습니다. 작업을 다시 집어 갔을 때 겹치지 않게 먼저 비웁니다.

        @param items: 묶음에 든 표본
        """
        await self._session.execute(
            delete(DatasetExportItemRow).where(DatasetExportItemRow.export_id == export_id)
        )
        self._session.add_all(
            DatasetExportItemRow(
                export_id=export_id,
                sample_id=item.sample_id,
                message_id=item.message_id,
                pair_hash=item.pair_hash,
                mask_count=item.mask_count,
            )
            for item in items
        )
        await self._session.flush()

    async def count_items(self, export_id: uuid.UUID) -> int:
        """묶음에 든 표본의 수를 셉니다."""
        statement = (
            select(func.count())
            .select_from(DatasetExportItemRow)
            .where(DatasetExportItemRow.export_id == export_id)
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count

    async def delete(self, export_id: uuid.UUID) -> bool:
        """
        묶음을 목록에서 지웁니다. 묶음에 든 표본의 줄도 함께 지워집니다.

        @returns: 지웠으면 True
        """
        result = await self._session.execute(
            delete(DatasetExportRow)
            .where(DatasetExportRow.id == export_id)
            .returning(DatasetExportRow.id)
        )
        return result.scalar_one_or_none() is not None
