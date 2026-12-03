"""
@file alarm_service.py
@description service 계층(SVC-SCHD-03) — 울리는 알람과 알림을 끄거나 조금 뒤로 미룹니다. 음성의 대답과 화면의 단추가 함께 씁니다(SC-02, SC-03).
@module backend.app.services.alarm_service

알람을 울리고 알림을 내보내는 일은 작업 실행기가 맡습니다. 여기서는 수행 기록의 상태만 고치고,
작업 실행기가 고쳐진 기록을 보고 울리기를 그치거나 다시 울립니다.

말로 한 대답은 알람과 알림을 조금 다르게 다룹니다. 알람은 울리는 동안 언제든 대답을 듣습니다.
알림은 소리가 이어지지 않으므로, 말한 뒤 잠깐 동안만 대답을 듣고 그 뒤에는 보통의 대화로 넘깁니다.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.errors import ApiError
from backend.app.services.alarm_phrases import (
    AlarmAnswerKind,
    classify_alarm_answer,
    dismissed_notice,
    snoozed_notice,
)
from shared.config.settings import AlarmSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus, ScheduleKind

_KINDS = (ScheduleKind.ALARM, ScheduleKind.REMINDER)
_RINGING = (RunStatus.RINGING,)


class _Scope(StrEnum):
    """대답이 닿는 범위."""

    ALL = "all"  # 울리는 알람과 알림 모두(화면의 단추)
    VOICE = "voice"  # 말로 한 대답: 알람 모두와, 방금 말한 알림
    ALARMS = "alarms"  # 소리가 울리는 알람만("그만")


@dataclass(frozen=True)
class _Answered:
    """
    대답이 닿은 수행 기록의 요약.

    @param count: 건수
    @param has_alarm: 그 가운데 알람이 있는지
    """

    count: int
    has_alarm: bool


def _is_alarm(run: ScheduleRunRow) -> bool:
    return run.kind == ScheduleKind.ALARM.value


def _not_ringing() -> ApiError:
    return ApiError(
        status.HTTP_404_NOT_FOUND, "alarm_not_ringing", "울리고 있는 알람이나 알림이 아닙니다"
    )


class AlarmService:
    """
    알람 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param settings: 미루는 시간의 기본값과 한도, 알림의 대답을 듣는 시간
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
        # 이 시각까지는 말로 한 대답을 알림에도 받습니다. 알림을 말할 때마다 다시 정합니다.
        self._reminder_answers_until: datetime | None = None
        # 끄거나 미룬 뒤에 부르는 함수. 화면에 알리는 쪽이 바로 다시 살피도록 걸어 둡니다.
        self._on_changed: Callable[[], None] | None = None

    def set_change_listener(self, listener: Callable[[], None]) -> None:
        """
        알람이나 알림을 끄거나 미룬 뒤에 부를 함수를 정합니다.

        @param listener: 기다리지 않고 바로 돌아오는 함수
        """
        self._on_changed = listener

    def listen_for_reminder_answers(self) -> None:
        """알림을 말했음을 적습니다. 지금부터 잠깐 동안은 말로 한 대답을 알림에도 받습니다."""
        wait = timedelta(seconds=self._settings.reminder_answer_seconds)
        self._reminder_answers_until = self._now() + wait

    async def dismiss_ringing(self) -> int:
        """
        울리고 있는 알람과 알림을 모두 끕니다.

        @returns: 끈 건수
        """
        return (await self._dismiss(_Scope.ALL)).count

    async def snooze_ringing(self, minutes: int | None = None) -> int | None:
        """
        울리고 있는 알람과 알림을 모두 조금 뒤로 미룹니다.

        @param minutes: 미루는 시간(분). 비우면 기본값, 한도를 넘으면 한도까지
        @returns: 실제로 미룬 시간(분). 울리는 것이 없으면 None
        """
        actual = self._snooze_minutes(minutes)
        answered = await self._snooze(_Scope.ALL, actual)
        return actual if answered.count else None

    async def dismiss_one(self, run_id: uuid.UUID) -> None:
        """
        울리고 있는 알람이나 알림 하나를 끕니다(화면의 "끄기" 단추).

        @param run_id: 수행 기록의 번호
        @raises ApiError 그 번호가 지금 울리고 있지 않을 때(404)
        """
        dismissed = await self._dismiss(_Scope.ALL, run_id=run_id)
        if not dismissed.count:
            raise _not_ringing()

    async def snooze_one(self, run_id: uuid.UUID, minutes: int | None = None) -> int:
        """
        울리고 있는 알람이나 알림 하나를 조금 뒤로 미룹니다(화면의 "5분 뒤 다시" 단추).

        @param run_id: 수행 기록의 번호
        @param minutes: 미루는 시간(분). 비우면 기본값, 한도를 넘으면 한도까지
        @returns: 실제로 미룬 시간(분)
        @raises ApiError 그 번호가 지금 울리고 있지 않을 때(404)
        """
        actual = self._snooze_minutes(minutes)
        snoozed = await self._snooze(_Scope.ALL, actual, run_id=run_id)
        if not snoozed.count:
            raise _not_ringing()
        return actual

    async def answer_by_voice(self, text: str) -> str | None:
        """
        알아들은 말이 울리는 알람이나 알림에 한 대답이면 그대로 따르고, 답할 말을 돌려줍니다.

        @param text: 알아들은 말
        @returns: 소리 내어 답할 말. 대답이 아니거나 대답을 들을 알람과 알림이 없으면 None
        """
        answer = classify_alarm_answer(text, call_name=self._call_name)
        if answer is None:
            return None

        # 미루기
        if answer.kind is AlarmAnswerKind.SNOOZE:
            minutes = self._snooze_minutes(answer.minutes)
            snoozed = await self._snooze(_Scope.VOICE, minutes)
            if not snoozed.count:
                return None
            return snoozed_notice(minutes, has_alarm=snoozed.has_alarm)

        # 끄기: "그만"은 소리가 울리는 알람에만 대답으로 봅니다.
        scope = _Scope.ALARMS if answer.is_stop_command else _Scope.VOICE
        dismissed = await self._dismiss(scope)
        if not dismissed.count:
            return None
        return dismissed_notice(has_alarm=dismissed.has_alarm)

    def _snooze_minutes(self, minutes: int | None) -> int:
        """미루는 시간을 기본값과 한도에 맞춥니다."""
        wanted = minutes if minutes is not None else self._settings.snooze_minutes
        return max(1, min(wanted, self._settings.max_snooze_minutes))

    async def _claim(
        self, session: AsyncSession, scope: _Scope, run_id: uuid.UUID | None
    ) -> Sequence[ScheduleRunRow]:
        """대답이 닿는 수행 기록을 잠가서 내줍니다. 번호를 적으면 그 하나만 내줍니다."""
        runs = await SchedulesRepository(session).claim_runs(
            statuses=_RINGING, kinds=_KINDS, skip_locked=False
        )
        if run_id is not None:
            return [run for run in runs if run.id == run_id]
        if scope is _Scope.ALL:
            return runs
        if scope is _Scope.ALARMS:
            return [run for run in runs if _is_alarm(run)]

        # 말로 한 대답: 알림은 말한 지 얼마 안 됐을 때만 대답으로 받습니다.
        until = self._reminder_answers_until
        if until is not None and self._now() <= until:
            return runs
        return [run for run in runs if _is_alarm(run)]

    def _notify_changed(self, answered: _Answered) -> None:
        """끄거나 미룬 것이 있으면 걸어 둔 함수를 부릅니다."""
        if answered.count and self._on_changed is not None:
            self._on_changed()

    async def _dismiss(self, scope: _Scope, *, run_id: uuid.UUID | None = None) -> _Answered:
        """범위 안의 울리는 알람과 알림을 끕니다."""
        now = self._now()
        async with session_scope(self._session_factory) as session:
            runs = await self._claim(session, scope, run_id)
            for run in runs:
                run.status = RunStatus.DISMISSED.value
                run.finished_at = now
            answered = _Answered(count=len(runs), has_alarm=any(map(_is_alarm, runs)))
        self._notify_changed(answered)
        return answered

    async def _snooze(
        self, scope: _Scope, minutes: int, *, run_id: uuid.UUID | None = None
    ) -> _Answered:
        """범위 안의 울리는 알람과 알림을 그만큼 뒤로 미룹니다."""
        ring_at = self._now() + timedelta(minutes=minutes)
        async with session_scope(self._session_factory) as session:
            runs = await self._claim(session, scope, run_id)
            for run in runs:
                run.status = RunStatus.SNOOZED.value
                run.ring_at = ring_at
                run.snooze_count += 1
            answered = _Answered(count=len(runs), has_alarm=any(map(_is_alarm, runs)))
        self._notify_changed(answered)
        return answered
