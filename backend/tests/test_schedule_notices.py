"""
@file test_schedule_notices.py
@description 울리는 알람과 알림을 화면에 알리고, 알림과 놓친 예약을 말로 알리는 서비스를 확인합니다(SC-03, SC-06).
@module backend.tests.test_schedule_notices
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.speech_engines import Transcript
from backend.app.schemas.alarms import EVENT_ALARMS, RingingList
from backend.app.services.alarm_phrases import NOTICE_REMINDER_DISMISSED
from backend.app.services.schedule_notice_service import ScheduleNoticeService
from backend.app.services.status_stream_service import StatusStreamService
from backend.tests.chat_fakes import ScriptedEngines
from backend.tests.conftest import build_test_settings
from backend.tests.voice_fakes import FakeAgentLink, FakeRecognizer, FakeSynthesizer
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus
from shared.domain.voice import ListeningState, SpeechEndReason
from shared.protocol.host_link import (
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
    KIND_VOICE_LISTENING,
    SpeechFinished,
    SpeechSegmentStarted,
    UtteranceAudio,
    UtteranceEnd,
    UtteranceStart,
    VoiceListening,
    pack_audio,
)

pytestmark = pytest.mark.db

_REMINDER_TEXT = "알림이에요. 택배 보내기 시간이에요."


@pytest.fixture
def recognizer() -> FakeRecognizer:
    return FakeRecognizer()


@pytest.fixture
def synthesizer() -> FakeSynthesizer:
    return FakeSynthesizer()


@pytest.fixture
def app(
    db_engine: AsyncEngine, recognizer: FakeRecognizer, synthesizer: FakeSynthesizer
) -> FastAPI:
    return create_app(
        build_test_settings(),
        engine=db_engine,
        chat_engines=ScriptedEngines(),
        recognizer=recognizer,
        synthesizer=synthesizer,
    )


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    yield factory
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))


@pytest.fixture
def notices(app: FastAPI, session_factory: SessionFactory) -> ScheduleNoticeService:
    service: ScheduleNoticeService = app.state.schedule_notice_service
    return service


@pytest.fixture
async def agent(app: FastAPI) -> AsyncIterator[FakeAgentLink]:
    """백엔드에 붙어, 호출어를 기다리는 중이라고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(app.state.host_connection_service.serve(link))
    await link.hello()
    await _listening(link, ListeningState.STANDBY)
    yield link
    link.disconnect()
    await serving
    await app.state.schedule_notice_service.aclose()
    await app.state.voice_turn_service.aclose()


@pytest.fixture
def shown(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> list[RingingList]:
    """화면으로 나간 울리는 목록을 차례로 모읍니다."""
    stream: StatusStreamService = app.state.status_stream_service
    lists: list[RingingList] = []
    original = stream.publish

    def spy(name: str, payload: Any, *, keep: bool) -> None:
        if name == EVENT_ALARMS:
            lists.append(payload)
        original(name, payload, keep=keep)

    monkeypatch.setattr(stream, "publish", spy)
    return lists


async def _listening(agent: FakeAgentLink, state: ListeningState) -> None:
    await agent.send(KIND_VOICE_LISTENING, VoiceListening(state=state))
    await agent.sync()


async def _add(factory: SessionFactory, **values: Any) -> uuid.UUID:
    """방금 울리기 시작한 알림의 수행 기록 하나를 넣습니다."""
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "kind": "reminder",
        "title": "택배 보내기",
        "expected_at": now,
        "ring_at": now,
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


async def _set(factory: SessionFactory, run_id: uuid.UUID, **values: Any) -> None:
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).get_run(run_id)
        assert run is not None
        for name, value in values.items():
            setattr(run, name, value)


async def _play_to_the_end(agent: FakeAgentLink) -> dict[str, Any]:
    """말하기 하나를 받아 끝까지 재생한 것으로 알리고, 끝을 알린 메시지를 내줍니다."""
    segments: set[int] = set()
    while True:
        envelope = await agent.receive()
        if envelope.kind == KIND_SPEECH_END:
            break
        assert envelope.kind == KIND_SPEECH_AUDIO
        segments.add(int(envelope.payload["segment"]))
    speech_id = str(envelope.payload["speech_id"])
    for segment in sorted(segments):
        started = SpeechSegmentStarted(speech_id=speech_id, segment=segment)
        await agent.send(KIND_SPEECH_SEGMENT_STARTED, started)
    finished = SpeechFinished(speech_id=speech_id, reason=SpeechEndReason.COMPLETED)
    await agent.send(KIND_SPEECH_FINISHED, finished)
    await agent.sync()
    return envelope.payload


# ── 화면에 알리기 ───────────────────────────────────────────


async def test_the_screen_is_told_what_is_ringing(
    notices: ScheduleNoticeService, shown: list[RingingList], session_factory: SessionFactory
) -> None:
    now = datetime.now(UTC)
    alarm = await _add(session_factory, kind="alarm", title="기상", ring_at=now)
    old = now - timedelta(minutes=10)
    reminder = await _add(session_factory, ring_at=old, expected_at=old)
    await _add(session_factory, title="미룬 것", status=RunStatus.SNOOZED.value)
    await _add(session_factory, kind="command", title="뉴스", status=RunStatus.PENDING.value)

    await notices.tick()
    await notices.tick()

    # 먼저 울리기 시작한 것부터 보이고, 바뀌지 않으면 다시 알리지 않습니다.
    assert len(shown) == 1
    assert [(item.id, item.kind, item.title) for item in shown[0].items] == [
        (reminder, "reminder", "택배 보내기"),
        (alarm, "alarm", "기상"),
    ]
    assert notices.ringing == shown[0]

    await _set(session_factory, alarm, status=RunStatus.DISMISSED.value)
    await notices.tick()
    assert [item.id for item in shown[-1].items] == [reminder]


# ── 알림 말하기 ────────────────────────────────────────────


async def test_a_reminder_is_spoken_once_and_then_listens_for_an_answer(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
) -> None:
    await _add(session_factory)

    await notices.tick()
    end = await _play_to_the_end(agent)
    await notices.drain()
    await notices.tick()
    await notices.drain()

    # 한 번만 말하고, 다 말한 뒤에는 호출어 없이 대답을 듣게 합니다.
    assert synthesizer.texts == [_REMINDER_TEXT]
    assert end["follow_up_seconds"] == 30.0


async def test_a_snoozed_reminder_is_spoken_again_when_it_returns(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
) -> None:
    run_id = await _add(session_factory)
    await notices.tick()
    await _play_to_the_end(agent)
    await notices.drain()

    # 미뤘다가 다시 울리면 울리기 시작한 시각이 달라집니다.
    await _set(session_factory, run_id, status=RunStatus.SNOOZED.value)
    await notices.tick()
    again = datetime.now(UTC) + timedelta(seconds=1)
    await _set(session_factory, run_id, status=RunStatus.RINGING.value, ring_at=again)
    await notices.tick()
    await _play_to_the_end(agent)
    await notices.drain()

    assert synthesizer.texts == [_REMINDER_TEXT, _REMINDER_TEXT]


async def test_a_reminder_waits_while_the_user_is_talking(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
) -> None:
    await _add(session_factory)
    await _listening(agent, ListeningState.LISTENING)

    await notices.tick()
    assert synthesizer.texts == []

    await _listening(agent, ListeningState.STANDBY)
    await notices.tick()
    await _play_to_the_end(agent)
    await notices.drain()
    assert synthesizer.texts == [_REMINDER_TEXT]


async def test_a_reminder_seen_too_late_stays_on_the_screen_only(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    shown: list[RingingList],
    session_factory: SessionFactory,
) -> None:
    late = datetime.now(UTC) - timedelta(minutes=3)
    run_id = await _add(session_factory, ring_at=late, expected_at=late)

    await notices.tick()
    await notices.drain()

    assert synthesizer.texts == []
    assert [item.id for item in shown[-1].items] == [run_id]


async def test_nothing_is_spoken_without_the_host_agent(
    notices: ScheduleNoticeService, synthesizer: FakeSynthesizer, session_factory: SessionFactory
) -> None:
    await _add(session_factory)
    missed = await _add(session_factory, status=RunStatus.MISSED.value, ring_at=None)

    await notices.tick()
    await notices.drain()

    # 소리를 낼 곳이 없으면 말하지 않고, 놓친 예약의 보고도 다음으로 미룹니다.
    assert synthesizer.texts == []
    assert (await _get(session_factory, missed)).reported_at is None


async def test_turn_it_off_right_after_the_reminder_dismisses_it(
    app: FastAPI,
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
) -> None:
    run_id = await _add(session_factory)
    await notices.tick()
    await _play_to_the_end(agent)
    await notices.drain()

    # 알림을 들은 사용자가 호출어 없이 "꺼 줘"라고 답합니다.
    recognizer.results.append(Transcript(text="꺼 줘"))
    await agent.send(KIND_UTTERANCE_START, UtteranceStart(utterance_id="u1", sample_rate=16_000))
    audio = UtteranceAudio(utterance_id="u1", audio=pack_audio(b"\x01\x00" * 1600))
    await agent.send(KIND_UTTERANCE_AUDIO, audio)
    await agent.send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id="u1"))
    assert (await agent.expect(KIND_UTTERANCE_RESULT))["outcome"] == "accepted"
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    assert synthesizer.texts == [_REMINDER_TEXT, NOTICE_REMINDER_DISMISSED]
    assert (await _get(session_factory, run_id)).status == RunStatus.DISMISSED.value


# ── 놓친 예약의 보고 ─────────────────────────────────────────


async def test_missed_schedules_are_reported_once(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
) -> None:
    seven = datetime(2026, 12, 3, 22, 0, tzinfo=UTC)
    skipped = await _add(
        session_factory,
        kind="alarm",
        title="기상",
        expected_at=seven,
        ring_at=None,
        status=RunStatus.MISSED.value,
        was_missed=True,
    )
    late = await _add(
        session_factory,
        kind="command",
        title="아침 뉴스 요약",
        command="뉴스 요약해 줘",
        expected_at=seven + timedelta(minutes=1),
        ring_at=None,
        status=RunStatus.PENDING.value,
        was_missed=True,
    )

    await notices.tick()
    await _play_to_the_end(agent)
    await notices.drain()
    await notices.tick()
    await notices.drain()

    assert synthesizer.texts == [
        "제때 하지 못한 예약이 2건 있어요. 기상, 아침 뉴스 요약. 1건은 건너뛰었고 1건은 지금 수행해요."
    ]
    for run_id in (skipped, late):
        assert (await _get(session_factory, run_id)).reported_at is not None
