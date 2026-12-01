"""
@file approval_repository.py
@description repository 계층(SVC-APRV-03) — 승인 요청(approvals)의 읽기와 쓰기입니다.
@module backend.app.repositories.approval_repository
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.tools import ApprovalRow
from shared.domain.tools import ApprovalStatus, DecisionChannel


class ApprovalRepository:
    """승인 요청의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, row: ApprovalRow) -> ApprovalRow:
        """
        승인 요청을 넣습니다.

        @param row: 넣을 요청
        @returns: DB가 채운 값(번호, 만든 시각)까지 읽은 요청
        """
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def get(self, approval_id: uuid.UUID) -> ApprovalRow | None:
        """승인 요청 한 건을 읽습니다."""
        return await self._session.get(ApprovalRow, approval_id)

    async def resolve(
        self,
        approval_id: uuid.UUID,
        *,
        status: ApprovalStatus,
        decided_via: DecisionChannel | None,
        resolved_at: datetime,
    ) -> ApprovalRow | None:
        """
        기다리던 요청을 끝난 상태로 바꿉니다. 이미 끝난 요청은 건드리지 않습니다.

        @param status: 끝난 상태(approved, denied, timed_out, cancelled)
        @param decided_via: 승인이나 거부를 받은 길. 시간 초과와 취소는 None
        @returns: 바꾼 요청. 없거나 이미 끝났으면 None
        """
        statement = (
            update(ApprovalRow)
            .where(ApprovalRow.id == approval_id)
            .where(ApprovalRow.status == ApprovalStatus.PENDING.value)
            .values(
                status=status.value,
                decided_via=decided_via.value if decided_via is not None else None,
                resolved_at=resolved_at,
            )
            .returning(ApprovalRow)
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def list_resolved(self, *, limit: int) -> Sequence[ApprovalRow]:
        """
        끝난 요청을 새로 끝난 것부터 내줍니다.

        @param limit: 최대 건수
        """
        statement = (
            select(ApprovalRow)
            .where(ApprovalRow.status != ApprovalStatus.PENDING.value)
            .order_by(ApprovalRow.created_at.desc(), ApprovalRow.id)
            .limit(limit)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def cancel_pending(self, *, resolved_at: datetime) -> int:
        """
        기다리는 중으로 남은 요청을 모두 취소로 바꿉니다. 백엔드가 다시 뜰 때 씁니다.

        @returns: 바꾼 건수
        """
        statement = (
            update(ApprovalRow)
            .where(ApprovalRow.status == ApprovalStatus.PENDING.value)
            .values(status=ApprovalStatus.CANCELLED.value, resolved_at=resolved_at)
            .returning(ApprovalRow.id)
        )
        return len((await self._session.execute(statement)).scalars().all())
