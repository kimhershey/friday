"""
@file tool_execution_repository.py
@description repository 계층(SVC-TOOL-06) — 활동 기록(tool_executions)을 넣고 읽습니다.
@module backend.app.repositories.tool_execution_repository

고치거나 지우는 길은 두지 않습니다. 활동 기록은 프라이데이도 바꿀 수 없어야 합니다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.tools import ToolExecutionRow
from shared.domain.tools import ApprovalStatus, ExecutionOutcome


@dataclass(frozen=True)
class ActivityFilter:
    """
    활동 기록을 거르는 조건. 비운 항목은 거르지 않습니다.

    @param outcomes: 이 결과들만
    @param approval_statuses: 승인이 이렇게 끝난 것만
    @param grades: 이 등급들만
    @param query: 이름, 대상, 사용자의 말에 이 글이 들어 있는 것만
    @param since: 이 시각부터
    @param until: 이 시각 전까지
    @param turn_id: 이 턴의 기록만
    """

    outcomes: Sequence[ExecutionOutcome] = ()
    approval_statuses: Sequence[ApprovalStatus] = ()
    grades: Sequence[int] = ()
    query: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    turn_id: str | None = None


def _escape_like(text: str) -> str:
    """찾는 글의 특수 문자가 글자 그대로 찾아지게 합니다."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _conditions(criteria: ActivityFilter) -> list[ColumnElement[bool]]:
    """거르는 조건을 SQL 조건으로 바꿉니다."""
    conditions: list[ColumnElement[bool]] = []
    if criteria.outcomes:
        values = [outcome.value for outcome in criteria.outcomes]
        conditions.append(ToolExecutionRow.outcome.in_(values))
    if criteria.approval_statuses:
        values = [status.value for status in criteria.approval_statuses]
        conditions.append(ToolExecutionRow.approval_status.in_(values))
    if criteria.grades:
        conditions.append(ToolExecutionRow.grade.in_(list(criteria.grades)))
    if criteria.query:
        pattern = f"%{_escape_like(criteria.query)}%"
        conditions.append(
            or_(
                ToolExecutionRow.title.ilike(pattern, escape="\\"),
                ToolExecutionRow.target.ilike(pattern, escape="\\"),
                ToolExecutionRow.request_text.ilike(pattern, escape="\\"),
            )
        )
    if criteria.since is not None:
        conditions.append(ToolExecutionRow.created_at >= criteria.since)
    if criteria.until is not None:
        conditions.append(ToolExecutionRow.created_at < criteria.until)
    if criteria.turn_id is not None:
        conditions.append(ToolExecutionRow.turn_id == criteria.turn_id)
    return conditions


class ToolExecutionRepository:
    """활동 기록의 넣기와 읽기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, row: ToolExecutionRow) -> ToolExecutionRow:
        """
        기록 한 건을 넣습니다.

        @param row: 넣을 기록
        @returns: DB가 채운 값(번호, 만든 시각)까지 읽은 기록
        """
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def get(self, execution_id: uuid.UUID) -> ToolExecutionRow | None:
        """기록 한 건을 읽습니다."""
        return await self._session.get(ToolExecutionRow, execution_id)

    async def list_rows(
        self, criteria: ActivityFilter, *, limit: int, offset: int
    ) -> Sequence[ToolExecutionRow]:
        """
        조건에 맞는 기록을 새것부터 내줍니다.

        @param criteria: 거르는 조건
        @param limit: 최대 건수
        @param offset: 건너뛸 건수
        """
        statement = (
            select(ToolExecutionRow)
            .where(*_conditions(criteria))
            .order_by(ToolExecutionRow.created_at.desc(), ToolExecutionRow.id)
            .limit(limit)
            .offset(offset)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def count(self, criteria: ActivityFilter) -> int:
        """조건에 맞는 기록의 건수를 셉니다."""
        statement = select(func.count()).select_from(ToolExecutionRow).where(*_conditions(criteria))
        return (await self._session.execute(statement)).scalar_one()
