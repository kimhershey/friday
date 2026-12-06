"""
@file procedure_repository.py
@description repository 계층(SVC-BLT) — 이름을 붙여 저장한 절차(procedures)의 읽기와 쓰기입니다(AG-07).
@module backend.app.repositories.procedure_repository
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.jobs import ProcedureRow

# 이름을 견주는 정렬 규칙: 글자 값의 차례(어느 PostgreSQL에나 있음)
_NAME_ORDER_COLLATION = "C"


class ProcedureRepository:
    """저장한 절차의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, procedure_id: uuid.UUID) -> ProcedureRow | None:
        """절차 하나를 번호로 읽습니다."""
        return await self._session.get(ProcedureRow, procedure_id)

    async def find_by_key(self, name_key: str) -> ProcedureRow | None:
        """이름을 견주는 값이 같은 절차를 찾습니다."""
        statement = select(ProcedureRow).where(ProcedureRow.name_key == name_key)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def list_rows(self) -> Sequence[ProcedureRow]:
        """
        절차를 이름의 차례로 내줍니다.

        DB를 만든 지역 설정에 따라 한글과 빈칸의 차례가 달라지지 않도록 글자 값의 차례("C")로 견줍니다.
        """
        by_name = ProcedureRow.name.collate(_NAME_ORDER_COLLATION)
        statement = select(ProcedureRow).order_by(by_name, ProcedureRow.id)
        return (await self._session.execute(statement)).scalars().all()

    async def count(self) -> int:
        """저장된 절차의 수를 셉니다."""
        statement = select(func.count()).select_from(ProcedureRow)
        return int((await self._session.execute(statement)).scalar_one())

    async def add(self, *, name: str, name_key: str, steps: list[str]) -> ProcedureRow:
        """
        절차를 새로 넣습니다. 같은 이름이 있는지는 부르는 쪽이 먼저 봅니다.

        @param name: 보이는 이름
        @param name_key: 이름을 견주는 값
        @param steps: 단계(차례대로)
        """
        row = ProcedureRow(name=name, name_key=name_key, steps=steps)
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def replace_steps(
        self, row: ProcedureRow, *, name: str, steps: list[str]
    ) -> ProcedureRow:
        """
        있던 절차의 이름 표기와 단계를 새것으로 바꿉니다.

        @param row: 바꿀 절차
        @param name: 보이는 이름(빈칸이나 대소문자를 다르게 적었으면 새 표기로)
        @param steps: 새 단계
        """
        row.name = name
        row.steps = steps
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def mark_run(self, row: ProcedureRow, *, now: datetime) -> None:
        """
        절차를 실행했다고 적습니다.

        @param row: 실행한 절차
        @param now: 실행한 시각
        """
        row.run_count += 1
        row.last_run_at = now
        await self._session.flush()

    async def delete(self, row: ProcedureRow) -> None:
        """절차를 지웁니다."""
        await self._session.delete(row)
        await self._session.flush()
