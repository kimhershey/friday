"""
@file ringer.py
@description 작업 실행기(SCH-TIME-02) — 알람과 알림의 발동. 시각이 된 알람을 울리게 하고 알림을 내보내며, 대답이 없으면 그칩니다(SC-02, SC-03).
@module scheduler.timing.ringer

알람의 상태는 수행 기록(schedule_runs)에만 있습니다. 여기서는 간격마다 기록을 읽어 상태를 넘기고,
지금 울려야 하는 알람의 목록이 바뀌면 호스트 에이전트에 알립니다. "일어났어"나 "5분만 더" 같은 대답은
백엔드가 듣고 기록을 고치며, 여기서는 고쳐진 기록을 보고 울리기를 그치거나 다시 울립니다.
추론 엔진도 백엔드도 쓰지 않으므로, 모델이 내려가 있어도 알람은 울립니다(PW-08).

알림(SC-03)도 같은 상태를 거칩니다. 다만 소리를 되풀이하지 않으므로 호스트 에이전트에는 알리지 않고,
백엔드가 울리는 중인 알림을 보고 한 번 말하고 화면에 띄웁니다.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from scheduler.timing.ports import AlarmBell
from shared.config.settings import AlarmSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus, ScheduleKind
from shared.protocol.alarm_link import MAX_RINGING_ALARMS, RingingAlarm

logger = logging.getLogger(__name__)

_KINDS = (ScheduleKind.ALARM, ScheduleKind.REMINDER)
_LIVE_STATUSES = (RunStatus.PENDING, RunStatus.RINGING, RunStatus.SNOOZED)


def _as_ringing(run: ScheduleRunRow) -> RingingAlarm:
    """울리고 있는 수행 기록을 호스트 에이전트에 보낼 모양으로 바꿉니다."""
    assert run.ring_at is not None  # noqa: S101
    return RingingAlarm(run_id=str(run.id), title=run.title, ringing_since=run.ring_at)


class AlarmRinger:
    """
    알람 울리기.

    @param session_factory: DB 세션을 만드는 공장
    @param bell: 알람을 울리는 곳(호스트 에이전트)
    @param settings: 대답이 없을 때 그치는 시간
    @param tick_seconds: 수행 기록을 살피는 간격
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        bell: AlarmBell,
        settings: AlarmSettings,
        tick_seconds: float,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._bell = bell
        self._settings = settings
        self._tick_seconds = tick_seconds
        self._now = now
        # 호스트 에이전트에 마지막으로 알린 목록. 바뀌었을 때만 다시 알립니다.
        self._shown: tuple[RingingAlarm, ...] | None = None

    def _advance(self, run: ScheduleRunRow, now: datetime) -> None:
        """알람이나 알림 하나의 상태를 시각에 맞게 넘깁니다."""
        status = RunStatus(run.status)
        # 시각이 된 알람: 울리기 시작합니다.
        if status is RunStatus.PENDING:
            run.status = RunStatus.RINGING.value
            run.ring_at = now
            return
        # 조금 뒤에 다시 울리기로 한 알람: 그 시각이 되면 다시 울립니다.
        if status is RunStatus.SNOOZED:
            if run.ring_at is None or run.ring_at <= now:
                run.status = RunStatus.RINGING.value
                run.ring_at = now
            return
        # 울리는 알람: 대답 없이 너무 오래 울렸으면 그칩니다. 알림은 알린 것으로 치고 화면에서 거둡니다.
        limit = timedelta(seconds=self._settings.max_ring_seconds)
        if run.ring_at is None or now - run.ring_at <= limit:
            return
        is_alarm = run.kind == ScheduleKind.ALARM.value
        run.status = (RunStatus.UNANSWERED if is_alarm else RunStatus.NOTIFIED).value
        run.finished_at = now
        logger.info("대답이 없어 %s을 그칩니다", "알람" if is_alarm else "알림")

    async def tick(self) -> tuple[RingingAlarm, ...]:
        """
        알람과 알림의 상태를 넘기고, 울려야 하는 알람의 목록이 바뀌었으면 호스트 에이전트에 알립니다.

        @returns: 지금 울려야 하는 알람의 목록. 알림은 소리를 되풀이하지 않으므로 넣지 않습니다.
        """
        now = self._now()
        async with session_scope(self._session_factory) as session:
            repository = SchedulesRepository(session)
            runs = await repository.claim_runs(statuses=_LIVE_STATUSES, kinds=_KINDS)
            for run in runs:
                self._advance(run, now)
            ringing = [
                run
                for run in runs
                if run.status == RunStatus.RINGING.value and run.kind == ScheduleKind.ALARM.value
            ]
            ringing.sort(key=lambda run: (run.ring_at, str(run.id)))
            alarms = tuple(_as_ringing(run) for run in ringing[:MAX_RINGING_ALARMS])

        # 목록이 바뀌었을 때만 알립니다. 거래를 마친 뒤에 알려, 알린 것과 기록이 어긋나지 않게 합니다.
        if alarms != self._shown:
            await self._bell.show(alarms)
            self._shown = alarms
        return alarms

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 알람을 살핍니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        while not stop_event.is_set():
            await self.tick()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._tick_seconds)
            except TimeoutError:
                continue
