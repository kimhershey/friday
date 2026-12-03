"""
@file schedules_repository.py
@description DB(CMN-DB-10) — 예약 저장소. schedules와 schedule_runs에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.schedules_repository

백엔드는 예약을 등록하고 고치며, 작업 실행기는 시각이 된 예약을 읽어 울리거나 수행합니다.
두 프로그램이 같은 저장소를 씁니다(SC-07).
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.domain.schedules import FINISHED_RUN_STATUSES, RunStatus, ScheduleKind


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

    async def next_waking_row(self, *, after: datetime) -> ScheduleRow | None:
        """
        PC를 깨워서 하기로 한 예약 가운데 가장 먼저 돌아오는 것. 없으면 None입니다.

        @param after: 이 시각 뒤에 돌아오는 것만 봅니다.
        """
        statement = (
            select(ScheduleRow)
            .where(
                ScheduleRow.is_enabled.is_(True),
                ScheduleRow.wakes_pc.is_(True),
                ScheduleRow.next_run_at > after,
            )
            .order_by(ScheduleRow.next_run_at, ScheduleRow.id)
            .limit(1)
        )
        return (await self._session.execute(statement)).scalars().first()

    async def next_snoozed_ring_at(self) -> datetime | None:
        """미뤄 둔 알람과 알림 가운데 가장 먼저 다시 울리는 시각. 없으면 None입니다."""
        statement = select(func.min(ScheduleRunRow.ring_at)).where(
            ScheduleRunRow.status == RunStatus.SNOOZED.value
        )
        found: datetime | None = (await self._session.execute(statement)).scalar_one_or_none()
        return found

    async def active_run_statuses(self, *, since: datetime) -> set[RunStatus]:
        """
        지금 울리거나 수행하고 있거나, 그러기를 기다리는 수행 기록의 상태를 모읍니다.

        @param since: 이 시각 뒤에 생겼거나 울리기 시작한 기록만 봅니다. 오래 남은 기록은 치지 않습니다.
        @returns: PENDING, RINGING, RUNNING 가운데 있는 것
        """
        active = (RunStatus.PENDING, RunStatus.RINGING, RunStatus.RUNNING)
        started_at = func.coalesce(ScheduleRunRow.ring_at, ScheduleRunRow.created_at)
        statement = (
            select(ScheduleRunRow.status)
            .where(
                ScheduleRunRow.status.in_([status.value for status in active]),
                started_at >= since,
            )
            .distinct()
        )
        found = (await self._session.execute(statement)).scalars().all()
        return {RunStatus(status) for status in found}

    async def has_other_active_runs(self, run_id: uuid.UUID) -> bool:
        """
        이 수행 기록 말고도 울리거나 수행하고 있거나, 그러기를 기다리는 것이 있는지 봅니다.

        @param run_id: 빼고 볼 수행 기록의 번호
        """
        active = (RunStatus.PENDING, RunStatus.RINGING, RunStatus.RUNNING)
        statement = (
            select(ScheduleRunRow.id)
            .where(
                ScheduleRunRow.id != run_id,
                ScheduleRunRow.status.in_([status.value for status in active]),
            )
            .limit(1)
        )
        return (await self._session.execute(statement)).first() is not None

    # ── 시각이 된 예약과 수행 기록 (작업 실행기) ─────────────────────

    async def claim_due(self, now: datetime, *, limit: int) -> Sequence[ScheduleRow]:
        """
        시각이 된 예약을 먼저 된 것부터 잠가서 내줍니다. 같은 거래 안에서 다음 시각을 고쳐야 합니다.

        다른 거래가 잡고 있는 줄은 건너뛰므로, 같은 예약이 두 번 돌아오지 않습니다.

        @param now: 지금 시각
        @param limit: 한 번에 내줄 최대 건수
        """
        statement = (
            select(ScheduleRow)
            .where(ScheduleRow.is_enabled.is_(True), ScheduleRow.next_run_at <= now)
            .order_by(ScheduleRow.next_run_at, ScheduleRow.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def add_run(self, run: ScheduleRunRow) -> ScheduleRunRow:
        """
        수행 기록 한 줄을 넣습니다.

        @param run: 넣을 기록
        @returns: 저장된 기록
        """
        self._session.add(run)
        await self._session.flush()
        await self._session.refresh(run)
        return run

    async def get_run(self, run_id: uuid.UUID) -> ScheduleRunRow | None:
        """수행 기록 하나를 읽습니다."""
        return await self._session.get(ScheduleRunRow, run_id)

    async def list_runs(
        self,
        *,
        statuses: Sequence[RunStatus] | None = None,
        kinds: Sequence[ScheduleKind] | None = None,
        limit: int = 100,
    ) -> Sequence[ScheduleRunRow]:
        """
        수행 기록을 먼저 생긴 것부터 내줍니다. 함께 생긴 것은 먼저 돌아올 예정이던 것부터입니다.

        @param statuses: 이 상태만. None이면 전부
        @param kinds: 이 종류만. None이면 전부
        @param limit: 최대 건수
        """
        statement = (
            select(ScheduleRunRow)
            .order_by(ScheduleRunRow.created_at, ScheduleRunRow.expected_at, ScheduleRunRow.id)
            .limit(limit)
        )
        if statuses is not None:
            statement = statement.where(
                ScheduleRunRow.status.in_([status.value for status in statuses])
            )
        if kinds is not None:
            statement = statement.where(ScheduleRunRow.kind.in_([kind.value for kind in kinds]))
        return (await self._session.execute(statement)).scalars().all()

    async def latest_runs(
        self, schedule_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, ScheduleRunRow]:
        """
        예약마다 가장 나중에 생긴 수행 기록을 내줍니다.

        @param schedule_ids: 예약의 번호
        @returns: 예약의 번호에서 수행 기록으로. 돌아온 적이 없는 예약은 빠집니다.
        """
        if not schedule_ids:
            return {}
        # 예약마다 나중에 생긴 것부터 차례를 매겨, 첫째만 고릅니다.
        newest_first = (ScheduleRunRow.created_at.desc(), ScheduleRunRow.expected_at.desc())
        order = func.row_number().over(
            partition_by=ScheduleRunRow.schedule_id, order_by=newest_first
        )
        ranked = (
            select(ScheduleRunRow.id, order.label("order"))
            .where(ScheduleRunRow.schedule_id.in_(schedule_ids))
            .subquery()
        )
        statement = (
            select(ScheduleRunRow)
            .join(ranked, ScheduleRunRow.id == ranked.c.id)
            .where(ranked.c.order == 1)
        )
        runs = (await self._session.execute(statement)).scalars().all()
        return {run.schedule_id: run for run in runs if run.schedule_id is not None}

    async def has_open_run(self, schedule_id: uuid.UUID) -> bool:
        """
        그 예약에 아직 끝나지 않은 수행 기록이 있는지 봅니다.

        @param schedule_id: 예약의 번호
        """
        finished = [status.value for status in FINISHED_RUN_STATUSES]
        statement = (
            select(ScheduleRunRow.id)
            .where(
                ScheduleRunRow.schedule_id == schedule_id,
                ScheduleRunRow.status.not_in(finished),
            )
            .limit(1)
        )
        return (await self._session.execute(statement)).first() is not None

    async def claim_runs(
        self,
        *,
        statuses: Sequence[RunStatus],
        kinds: Sequence[ScheduleKind],
        limit: int = 100,
        skip_locked: bool = True,
    ) -> Sequence[ScheduleRunRow]:
        """
        수행 기록을 잠가서 내줍니다. 같은 거래 안에서 상태를 고칠 때 씁니다.

        간격마다 살피는 쪽은 다른 거래가 잡고 있는 줄을 건너뛰고 다음에 다시 봅니다. 사용자의 대답처럼
        한 번뿐인 일은 건너뛰지 않고 풀릴 때까지 기다려, 대답이 빠지지 않게 합니다.

        @param statuses: 이 상태만
        @param kinds: 이 종류만
        @param limit: 최대 건수
        @param skip_locked: 다른 거래가 잡고 있는 줄을 건너뛸지. False면 풀릴 때까지 기다립니다.
        """
        statement = (
            select(ScheduleRunRow)
            .where(
                ScheduleRunRow.status.in_([status.value for status in statuses]),
                ScheduleRunRow.kind.in_([kind.value for kind in kinds]),
            )
            .order_by(ScheduleRunRow.created_at, ScheduleRunRow.expected_at, ScheduleRunRow.id)
            .limit(limit)
            .with_for_update(skip_locked=skip_locked)
        )
        # 기다린 사이에 고쳐진 값을 다시 읽도록, 이미 들고 있던 줄도 새로 채웁니다.
        statement = statement.execution_options(populate_existing=True)
        return (await self._session.execute(statement)).scalars().all()

    async def claim_unreported_missed(self, *, limit: int = 50) -> Sequence[ScheduleRunRow]:
        """
        제때를 놓쳤는데 아직 사용자에게 알리지 않은 수행 기록을 잠가서 내줍니다(SC-06).

        건너뛴 것과 늦게라도 수행하는 것을 함께 내줍니다. 돌아올 예정이던 순서입니다.

        @param limit: 최대 건수
        """
        is_missed = or_(
            ScheduleRunRow.status == RunStatus.MISSED.value, ScheduleRunRow.was_missed.is_(True)
        )
        statement = (
            select(ScheduleRunRow)
            .where(ScheduleRunRow.reported_at.is_(None), is_missed)
            .order_by(ScheduleRunRow.expected_at, ScheduleRunRow.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return (await self._session.execute(statement)).scalars().all()
