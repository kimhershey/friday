"""
@file schedules_repository.py
@description DB(CMN-DB-10) — 예약 저장소. schedules에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.schedules_repository

백엔드는 예약을 등록하고 고치며, 작업 실행기는 시각이 된 예약을 읽어 울리거나 수행합니다.
두 프로그램이 같은 저장소를 씁니다(SC-07).
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.schedules import ScheduleRow
from shared.domain.schedules import ScheduleKind


class SchedulesRepository:
    """예약의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, row: ScheduleRow) -> ScheduleRow:
        """
        예약 하나를 넣습니다.

        @param row: 넣을 예약
        @returns: 저장된 예약(번호와 시각이 채워져 있습니다)
        """
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def get(self, schedule_id: uuid.UUID) -> ScheduleRow | None:
        """예약 하나를 읽습니다."""
        return await self._session.get(ScheduleRow, schedule_id)

    async def list_rows(
        self, *, kinds: Sequence[ScheduleKind] | None = None
    ) -> Sequence[ScheduleRow]:
        """
        예약을 먼저 돌아오는 것부터 내줍니다. 다시 오지 않는 것과 꺼진 것은 뒤에 둡니다.

        @param kinds: 이 종류만. None이면 전부
        """
        statement = select(ScheduleRow).order_by(
            ScheduleRow.next_run_at.asc().nulls_last(), ScheduleRow.created_at, ScheduleRow.id
        )
        if kinds is not None:
            statement = statement.where(ScheduleRow.kind.in_([kind.value for kind in kinds]))
        return (await self._session.execute(statement)).scalars().all()

    async def count(self) -> int:
        """저장된 예약의 건수."""
        statement = select(func.count()).select_from(ScheduleRow)
        return int((await self._session.execute(statement)).scalar_one())

    async def save(self, row: ScheduleRow) -> ScheduleRow:
        """
        고친 예약을 반영하고 다시 읽습니다.

        @param row: 값을 고친 예약
        @returns: 반영된 예약
        """
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def delete(self, row: ScheduleRow) -> None:
        """예약 하나를 지웁니다."""
        await self._session.delete(row)
        await self._session.flush()

    async def next_wake_at(self) -> datetime | None:
        """PC를 깨워서 하기로 한 예약 가운데 가장 먼저 돌아오는 시각. 없으면 None입니다."""
        statement = select(func.min(ScheduleRow.next_run_at)).where(
            ScheduleRow.is_enabled.is_(True), ScheduleRow.wakes_pc.is_(True)
        )
        found: datetime | None = (await self._session.execute(statement)).scalar_one_or_none()
        return found
