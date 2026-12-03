"""
@file alarm_service.py
@description service 계층(SVC-SCHD-03) — 울리는 알람을 끄거나 조금 뒤로 미룹니다. 음성의 대답과 화면의 단추가 함께 씁니다(SC-02).
@module backend.app.services.alarm_service

알람을 울리는 일은 작업 실행기가 맡습니다. 여기서는 수행 기록의 상태만 고치고, 작업 실행기가
고쳐진 기록을 보고 울리기를 그치거나 다시 울립니다.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from backend.app.services.alarm_phrases import (
    NOTICE_DISMISSED,
    AlarmAnswerKind,
    classify_alarm_answer,
    snoozed_notice,
)
from shared.config.settings import AlarmSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.domain.schedules import RunStatus, ScheduleKind

_ALARM = (ScheduleKind.ALARM,)
_RINGING = (RunStatus.RINGING,)


class AlarmService:
    """
    알람 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param settings: 미루는 시간의 기본값과 한도
    @param call_name: 부르는 이름. 대답 앞에 붙어 있으면 떼고 봅니다.
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        settings: AlarmSettings,
        call_name: str,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._call_name = call_name
        self._now = now

    async def dismiss_ringing(self) -> int:
        """
        울리고 있는 알람을 모두 끕니다.

        @returns: 끈 알람의 건수
        """
        now = self._now()
        async with session_scope(self._session_factory) as session:
            runs = await SchedulesRepository(session).claim_runs(
                statuses=_RINGING, kinds=_ALARM, skip_locked=False
            )
            for run in runs:
                run.status = RunStatus.DISMISSED.value
                run.finished_at = now
            return len(runs)

    async def snooze_ringing(self, minutes: int | None = None) -> int | None:
        """
        울리고 있는 알람을 모두 조금 뒤로 미룹니다.

        @param minutes: 미루는 시간(분). 비우면 기본값, 한도를 넘으면 한도까지
        @returns: 실제로 미룬 시간(분). 울리는 알람이 없으면 None
        """
        wanted = minutes if minutes is not None else self._settings.snooze_minutes
        actual = max(1, min(wanted, self._settings.max_snooze_minutes))
        ring_at = self._now() + timedelta(minutes=actual)
        async with session_scope(self._session_factory) as session:
            runs = await SchedulesRepository(session).claim_runs(
                statuses=_RINGING, kinds=_ALARM, skip_locked=False
            )
            for run in runs:
                run.status = RunStatus.SNOOZED.value
                run.ring_at = ring_at
                run.snooze_count += 1
            return actual if runs else None

    async def answer_by_voice(self, text: str) -> str | None:
        """
        알아들은 말이 울리는 알람에 한 대답이면 그대로 따르고, 답할 말을 돌려줍니다.

        @param text: 알아들은 말
        @returns: 소리 내어 답할 말. 알람에 한 대답이 아니거나 울리는 알람이 없으면 None
        """
        answer = classify_alarm_answer(text, call_name=self._call_name)
        if answer is None:
            return None

        # 미루기
        if answer.kind is AlarmAnswerKind.SNOOZE:
            minutes = await self.snooze_ringing(answer.minutes)
            return snoozed_notice(minutes) if minutes is not None else None
        # 끄기
        dismissed = await self.dismiss_ringing()
        return NOTICE_DISMISSED if dismissed else None
