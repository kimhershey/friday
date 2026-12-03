"""
@file clock.py
@description 작업 실행기(SCH-TIME-01) — 예약 시계. 시각이 된 예약을 찾아 수행 기록을 만들고 다음 시각을 적습니다(SC-06, SC-07).
@module scheduler.timing.clock

시계는 울리거나 수행하지 않습니다. 시각이 된 예약마다 수행 기록(schedule_runs)을 한 줄 넣고,
울리는 쪽과 수행하는 쪽이 그 기록을 읽어 일합니다. 기록을 넣는 일과 다음 시각을 고치는 일을
한 거래로 묶어, 도중에 꺼져도 같은 예약이 두 번 돌아오거나 빠지지 않습니다.
PC가 꺼져 있어 놓친 예약은 예약마다 정한 대로 건너뛰거나 켜진 뒤에 바로 수행합니다.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shared.config.settings import ScheduleClockSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.domain.schedules import (
    MissedPolicy,
    Repeat,
    RunStatus,
    ScheduleTime,
    decide_due,
)

logger = logging.getLogger(__name__)


def _time_of(row: ScheduleRow) -> ScheduleTime:
    """테이블의 줄에서 예약이 돌아오는 때를 읽습니다."""
    return ScheduleTime(
        repeat=Repeat(row.repeat),
        at=row.at_time,
        on=row.on_date,
        weekdays=tuple(row.weekdays),
    )


class ScheduleClock:
    """
    예약 시계.

    @param session_factory: DB 세션을 만드는 공장
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param settings: 살피는 간격과 놓친 것으로 치는 기준
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        timezone: str,
        settings: ScheduleClockSettings,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._zone = ZoneInfo(timezone)
        self._settings = settings
        self._now = now

    async def tick(self) -> list[uuid.UUID]:
        """
        시각이 된 예약을 한 묶음 처리합니다.

        @returns: 새로 만든 수행 기록의 번호(먼저 된 예약부터)
        """
        now = self._now()
        grace = timedelta(seconds=self._settings.grace_seconds)
        created: list[uuid.UUID] = []

        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            due = await repository.claim_due(now, limit=self._settings.batch_size)
            for row in due:
                run = await self._turn_over(repository, row, now=now, grace=grace)
                created.append(run.id)
        return created

    async def _turn_over(
        self,
        repository: SchedulesRepository,
        row: ScheduleRow,
        *,
        now: datetime,
        grace: timedelta,
    ) -> ScheduleRunRow:
        """예약 하나의 수행 기록을 넣고, 다음 시각을 적거나 다시 오지 않는 예약을 지웁니다."""
        assert row.next_run_at is not None  # noqa: S101
        expected = row.next_run_at
        decision = decide_due(
            _time_of(row),
            MissedPolicy(row.missed_policy),
            expected=expected,
            now=now,
            zone=self._zone,
            grace=grace,
        )

        # 수행 기록: 한 번짜리 예약은 곧 지우므로 이름과 시킬 일을 옮겨 적습니다.
        is_skipped = decision.status is RunStatus.MISSED
        run = await repository.add_run(
            ScheduleRunRow(
                schedule_id=row.id,
                kind=row.kind,
                title=row.title,
                command=row.command,
                unattended_grade=row.unattended_grade,
                shuts_down_after=row.shuts_down_after,
                expected_at=expected,
                was_missed=decision.was_missed,
                status=decision.status.value,
                finished_at=now if is_skipped else None,
            )
        )
        if decision.was_missed:
            logger.info("놓친 예약을 %s", "건너뜁니다" if is_skipped else "지금 수행합니다")

        # 다음 시각: 다시 오지 않는 예약(한 번짜리)은 지웁니다. 기록은 남습니다.
        if decision.next_run_at is None:
            await repository.delete(row)
        else:
            row.next_run_at = decision.next_run_at
            row.last_run_at = now
            await repository.save(row)
        return run

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 시각이 된 예약을 살핍니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        while not stop_event.is_set():
            await self.tick()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._settings.tick_seconds)
            except TimeoutError:
                continue
