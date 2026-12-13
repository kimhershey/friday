"""
@file test_alarms.py
@description 울리는 알람에 한 대답을 가려내는 규칙과, 알람을 끄고 미루는 서비스를 확인합니다(SC-02).
@module backend.tests.test_alarms
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.services.alarm_phrases import (
    NOTICE_DISMISSED,
    NOTICE_REMINDER_DISMISSED,
    AlarmAnswer,
    AlarmAnswerKind,
    classify_alarm_answer,
)
from backend.app.services.alarm_service import AlarmService
from shared.config.settings import AlarmSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus

_NOW = datetime(2026, 12, 3, 22, 0, 30, tzinfo=UTC)
_DISMISS = AlarmAnswer(kind=AlarmAnswerKind.DISMISS)
# "그만"처럼 하던 일을 멈추라는 뜻으로도 쓰는 말.
_STOP = AlarmAnswer(kind=AlarmAnswerKind.DISMISS, is_stop_command=True)


def _snooze(minutes: int | None = None) -> AlarmAnswer:
    return AlarmAnswer(kind=AlarmAnswerKind.SNOOZE, minutes=minutes)


# ── 대답을 가려내는 규칙 ───────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("일어났어", _DISMISS),
        ("프라이데이, 일어났어!", _DISMISS),
        ("일어났습니다.", _DISMISS),
        ("이제 일어날게", _DISMISS),
        ("나 깼어", _DISMISS),
        ("알람 꺼 줘", _DISMISS),
        ("알람 좀 꺼", _DISMISS),
        ("알람 그만", _DISMISS),
        ("그만", _STOP),
        ("프라이데이 그만해", _STOP),
        ("꺼 줘", _DISMISS),
        ("알림 꺼 줘", _DISMISS),
        ("확인했어", _DISMISS),
        ("5분 뒤에 다시", _snooze(5)),
        ("알았어 알았어", _DISMISS),
        ("5분만 더", _snooze(5)),
        ("오 분만 더", _snooze(5)),
        ("십 분만 더 잘게", _snooze(10)),
        ("10분 뒤에 다시 깨워 줘", _snooze(10)),
        ("삼십 분 후에 다시 울려 줘", _snooze(30)),
        ("조금만 더", _snooze()),
        ("좀만 더 잘게", _snooze()),
        ("이따가 다시 깨워 줘", _snooze()),
        # 미루는 말이 섞여 있으면 꺼 달라는 말이 있어도 미룹니다.
        ("알았어, 5분만 더", _snooze(5)),
        ("그만하고 10분 뒤에 다시 울려", _snooze(10)),
    ],
)
def test_answers_to_a_ringing_alarm_are_told_apart(text: str, expected: AlarmAnswer) -> None:
    assert classify_alarm_answer(text, call_name="프라이데이") == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "오늘 날씨 어때?",
        "지금 몇 시야",
        "음악 꺼 줘",
        "프라이데이",
        "불 좀 꺼 줄래",
        "그만두지 말고 계속해",
    ],
)
def test_other_words_are_not_answers(text: str) -> None:
    assert classify_alarm_answer(text, call_name="프라이데이") is None


# ── 끄기와 미루기 ───────────────────────────────────────────


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    yield factory
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))


@pytest.fixture
def service(session_factory: SessionFactory) -> AlarmService:
    return AlarmService(
        session_factory=session_factory,
        settings=AlarmSettings(snooze_minutes=5, max_snooze_minutes=30, _env_file=None),
        call_name="프라이데이",
        now=lambda: _NOW,
    )


async def _add(factory: SessionFactory, **values: Any) -> uuid.UUID:
    """울리고 있는 알람의 수행 기록 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
        "expected_at": _NOW - timedelta(seconds=30),
        "ring_at": _NOW - timedelta(seconds=30),
        "status": RunStatus.RINGING.value,
    }
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).add_run(ScheduleRunRow(**{**defaults, **values}))
        return run.id


async def _get(factory: SessionFactory, run_id: uuid.UUID) -> ScheduleRunRow:
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).get_run(run_id)
        assert run is not None
        return run


@pytest.mark.db
async def test_i_am_up_turns_every_ringing_alarm_off(
    service: AlarmService, session_factory: SessionFactory
) -> None:
    first = await _add(session_factory)
    second = await _add(session_factory, title="약")
    snoozed = await _add(session_factory, status=RunStatus.SNOOZED.value)

    notice = await service.answer_by_voice("일어났어")

    assert notice == NOTICE_DISMISSED
    for run_id in (first, second):
        run = await _get(session_factory, run_id)
        assert (run.status, run.finished_at) == (RunStatus.DISMISSED.value, _NOW)
    # 미뤄 둔 알람은 그대로 두어, 그 시각에 다시 울립니다.
    assert (await _get(session_factory, snoozed)).status == RunStatus.SNOOZED.value


@pytest.mark.db
@pytest.mark.parametrize(
    ("text", "minutes", "notice"),
    [
        ("5분만 더", 5, "네, 5분 뒤에 다시 울리겠습니다."),
        ("십 분만 더", 10, "네, 10분 뒤에 다시 울리겠습니다."),
        ("조금만 더", 5, "네, 5분 뒤에 다시 울리겠습니다."),
        # 너무 길게 미루려 하면 한도까지만 미루고, 실제로 미룬 시간을 말합니다.
        ("두 시간 뒤가 아니라 120분 뒤에 다시 깨워", 30, "네, 30분 뒤에 다시 울리겠습니다."),
    ],
)
async def test_a_little_more_snoozes_the_alarm(
    service: AlarmService, session_factory: SessionFactory, text: str, minutes: int, notice: str
) -> None:
    run_id = await _add(session_factory)

    said = await service.answer_by_voice(text)

    run = await _get(session_factory, run_id)
    assert said == notice
    assert (run.status, run.snooze_count) == (RunStatus.SNOOZED.value, 1)
    assert run.ring_at == _NOW + timedelta(minutes=minutes)
    assert run.finished_at is None


@pytest.mark.db
async def test_nothing_is_answered_when_no_alarm_is_ringing(
    service: AlarmService, session_factory: SessionFactory
) -> None:
    reminder = await _add(session_factory, kind="reminder", status=RunStatus.PENDING.value)

    # 울리는 알람이 없으면 "그만"은 멈춤 명령으로, "5분만 더"는 보통의 말로 넘어갑니다.
    assert await service.answer_by_voice("그만") is None
    assert await service.answer_by_voice("5분만 더") is None
    assert await service.answer_by_voice("오늘 날씨 어때?") is None
    assert (await _get(session_factory, reminder)).status == RunStatus.PENDING.value


@pytest.mark.db
async def test_words_that_are_not_an_answer_leave_the_alarm_ringing(
    service: AlarmService, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory)

    assert await service.answer_by_voice("오늘 날씨 어때?") is None
    assert (await _get(session_factory, run_id)).status == RunStatus.RINGING.value


@pytest.mark.db
async def test_snoozing_twice_counts_twice(
    service: AlarmService, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory)

    await service.snooze_ringing()
    # 작업 실행기가 다시 울린 뒤에 한 번 더 미룹니다.
    async with session_scope(session_factory) as session:
        run = await SchedulesRepository(session).get_run(run_id)
        assert run is not None
        run.status = RunStatus.RINGING.value
    minutes = await service.snooze_ringing(3)

    assert minutes == 3
    assert (await _get(session_factory, run_id)).snooze_count == 2
    assert await service.dismiss_ringing() == 0


# ── 알림(SC-03) ────────────────────────────────────────────


class _Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock(_NOW)


@pytest.fixture
def timed_service(session_factory: SessionFactory, clock: _Clock) -> AlarmService:
    settings = AlarmSettings(snooze_minutes=5, reminder_answer_seconds=30, _env_file=None)
    return AlarmService(
        session_factory=session_factory, settings=settings, call_name="프라이데이", now=clock
    )


@pytest.mark.db
async def test_a_reminder_is_answered_by_voice_right_after_it_is_spoken(
    timed_service: AlarmService, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, kind="reminder", title="택배 보내기")
    timed_service.listen_for_reminder_answers()

    notice = await timed_service.answer_by_voice("꺼 줘")

    assert notice == NOTICE_REMINDER_DISMISSED
    run = await _get(session_factory, run_id)
    assert (run.status, run.finished_at) == (RunStatus.DISMISSED.value, _NOW)


@pytest.mark.db
async def test_a_reminder_is_put_off_by_voice(
    timed_service: AlarmService, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, kind="reminder", title="택배 보내기")
    timed_service.listen_for_reminder_answers()

    notice = await timed_service.answer_by_voice("5분 뒤에 다시")

    assert notice == "네, 5분 뒤에 다시 알려 드리겠습니다."
    run = await _get(session_factory, run_id)
    assert (run.status, run.ring_at) == (RunStatus.SNOOZED.value, _NOW + timedelta(minutes=5))


@pytest.mark.db
async def test_a_reminder_stops_listening_after_a_while(
    timed_service: AlarmService, clock: _Clock, session_factory: SessionFactory
) -> None:
    """알림은 화면에 오래 남으므로, 말한 지 한참 뒤의 말은 대답이 아니라 보통의 대화로 넘깁니다."""
    run_id = await _add(session_factory, kind="reminder", title="택배 보내기")

    # 아직 말하지 않은 알림에는 대답을 받지 않습니다.
    assert await timed_service.answer_by_voice("꺼 줘") is None

    timed_service.listen_for_reminder_answers()
    clock.now = _NOW + timedelta(seconds=31)
    assert await timed_service.answer_by_voice("꺼 줘") is None
    assert await timed_service.answer_by_voice("이따가 날씨 알려 줘") is None
    assert (await _get(session_factory, run_id)).status == RunStatus.RINGING.value


@pytest.mark.db
async def test_stop_is_not_an_answer_to_a_reminder(
    timed_service: AlarmService, session_factory: SessionFactory
) -> None:
    """알림만 떠 있을 때의 "그만"은 하던 일을 멈추라는 말입니다. 알람이 울리면 알람만 끕니다."""
    reminder = await _add(session_factory, kind="reminder", title="택배 보내기")
    timed_service.listen_for_reminder_answers()

    assert await timed_service.answer_by_voice("그만") is None
    assert (await _get(session_factory, reminder)).status == RunStatus.RINGING.value

    alarm = await _add(session_factory)
    assert await timed_service.answer_by_voice("그만") == NOTICE_DISMISSED
    assert (await _get(session_factory, alarm)).status == RunStatus.DISMISSED.value
    assert (await _get(session_factory, reminder)).status == RunStatus.RINGING.value


@pytest.mark.db
async def test_the_buttons_reach_alarms_and_reminders_alike(
    timed_service: AlarmService, session_factory: SessionFactory
) -> None:
    alarm = await _add(session_factory)
    reminder = await _add(session_factory, kind="reminder", title="택배 보내기")

    assert await timed_service.snooze_ringing(10) == 10
    for run_id in (alarm, reminder):
        assert (await _get(session_factory, run_id)).status == RunStatus.SNOOZED.value
