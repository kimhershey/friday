"""
@file test_unheard_reports.py
@description 끝난 작업을 말로 알리고, 듣지 못한 보고를 적어 두었다가 다음 대화에서 다시 알리는지 확인합니다(AG-06, VR-12).
@module backend.tests.test_unheard_reports
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.speech_engines import Transcript
from backend.app.schemas.quiet_hours import QuietHoursBody
from backend.app.services import job_phrases
from backend.app.services.job_report_service import JobReportService
from backend.app.services.quiet_hours_service import QuietHoursService
from backend.app.services.schedule_notice_phrases import recall_notice
from backend.app.services.schedule_notice_service import ScheduleNoticeService
from backend.app.services.unheard_report_service import (
    MAX_UNHEARD_REPORTS,
    UNHEARD_REPORTS_SETTING_KEY,
    UnheardReportService,
)
from backend.tests.chat_fakes import ScriptedEngines
from backend.tests.conftest import build_test_settings
from backend.tests.report_fakes import forget_reports
from backend.tests.voice_fakes import FakeAgentLink, FakeRecognizer, FakeSynthesizer
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.jobs import JobRow
from shared.db.tables.schedules import ScheduleRunRow
from shared.db.tables.settings import SettingRow
from shared.domain.backup import REQUESTED_BY_USER_PAYLOAD_KEY
from shared.domain.jobs import JobKind, JobStatus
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

_NEWS = "예약해 둔 아침 뉴스 요약 결과입니다. 오늘은 맑아요."
_RECALLED_NEWS = f"아까 전하지 못한 보고입니다. {_NEWS}"


# ── 다시 알리는 말 ──────────────────────────────────────────


def test_one_unheard_report_is_told_as_it_was() -> None:
    assert recall_notice([_NEWS]) == _RECALLED_NEWS


def test_several_unheard_reports_are_told_together() -> None:
    notice = recall_notice(["백업을 마쳤습니다.", "모델 평가가 끝났습니다."])

    assert (
        notice == "아까 전하지 못한 보고가 2건 있습니다. 백업을 마쳤습니다. 모델 평가가 끝났습니다."
    )


def test_only_the_first_three_are_read_aloud() -> None:
    notice = recall_notice([f"보고 {number}입니다." for number in range(1, 6)])

    assert notice == (
        "아까 전하지 못한 보고가 5건 있습니다. 보고 1입니다. 보고 2입니다. 보고 3입니다."
        " 그 밖에 2건이 더 있습니다."
    )


# ── 준비물 ──────────────────────────────────────────────────


class _Clock:
    """테스트가 돌리는 시계."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **amount: float) -> None:
        self.now += timedelta(**amount)


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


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
async def factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    """남은 보고와 수행 기록을 치운 세션 공장. 끝나면 넣은 것을 다시 치웁니다."""
    session_factory = create_session_factory(db_engine)
    started_at = datetime.now(UTC) - timedelta(seconds=5)
    await forget_reports(session_factory)
    async with session_scope(session_factory) as session:
        await session.execute(delete(ScheduleRunRow))
    yield session_factory
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow).where(JobRow.created_at >= started_at))
    await forget_reports(session_factory)


@pytest.fixture
def unheard(factory: SessionFactory, clock: _Clock) -> UnheardReportService:
    return UnheardReportService(session_factory=factory, now=clock)


@pytest.fixture
def notices(
    app: FastAPI, factory: SessionFactory, unheard: UnheardReportService, clock: _Clock
) -> ScheduleNoticeService:
    """앱의 말하기와 음성 상태를 쓰되, 시계를 테스트가 돌리는 알림 서비스."""
    return ScheduleNoticeService(
        session_factory=factory,
        speech=app.state.speech_service,
        voice=app.state.voice_session_service,
        host=app.state.host_connection_service,
        stream=app.state.status_stream_service,
        alarms=app.state.alarm_service,
        quiet=app.state.quiet_hours_service,
        settings=app.state.settings.alarm,
        unheard=unheard,
        reports=(JobReportService(session_factory=factory, now=clock).collect,),
        now=clock,
    )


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
    await app.state.voice_turn_service.aclose()


@pytest.fixture
async def quiet(app: FastAPI, db_engine: AsyncEngine) -> AsyncIterator[QuietHoursService]:
    """지금을 가운데에 둔 조용한 시간을 켠 서비스. 끝나면 저장한 값을 지웁니다."""
    service: QuietHoursService = app.state.quiet_hours_service
    local = datetime.now(service.zone)
    start = (local - timedelta(hours=1)).time()
    end = (local + timedelta(hours=1)).time()
    await service.update_settings(QuietHoursBody(is_enabled=True, start=start, end=end))
    yield service
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(SettingRow).where(SettingRow.key.like("quiet_hours.%")))


async def _listening(agent: FakeAgentLink, state: ListeningState) -> None:
    await agent.send(KIND_VOICE_LISTENING, VoiceListening(state=state))
    await agent.sync()


async def _play(agent: FakeAgentLink, reason: SpeechEndReason = SpeechEndReason.COMPLETED) -> None:
    """말하기 하나를 받아 재생한 것으로 알립니다. 까닭을 주면 그 까닭으로 끝난 것으로 알립니다."""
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
    await agent.send(KIND_SPEECH_FINISHED, SpeechFinished(speech_id=speech_id, reason=reason))
    await agent.sync()


async def _speak(notices: ScheduleNoticeService, agent: FakeAgentLink) -> None:
    """한 번 살펴 말하게 하고, 그 말을 끝까지 재생한 것으로 알립니다."""
    await notices.tick()
    await _play(agent)
    await notices.drain()


async def _say_to_friday(
    app: FastAPI, agent: FakeAgentLink, recognizer: FakeRecognizer, utterance_id: str, text: str
) -> None:
    """말 한마디를 넘기고, 그 대답을 끝까지 재생한 것으로 알립니다."""
    recognizer.results.append(Transcript(text=text))
    start = UtteranceStart(utterance_id=utterance_id, sample_rate=16_000)
    await agent.send(KIND_UTTERANCE_START, start)
    audio = UtteranceAudio(utterance_id=utterance_id, audio=pack_audio(b"\x01\x00" * 1600))
    await agent.send(KIND_UTTERANCE_AUDIO, audio)
    await agent.send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id=utterance_id))
    assert (await agent.expect(KIND_UTTERANCE_RESULT))["outcome"] == "accepted"
    await _play(agent)
    await app.state.voice_turn_service.drain()


async def _texts(unheard: UnheardReportService) -> list[str]:
    return [report.text for report in await unheard.list_reports()]


# ── 듣지 못한 보고 적어 두기 ─────────────────────────────────


async def test_unheard_reports_are_kept_oldest_first(unheard: UnheardReportService) -> None:
    await unheard.add("첫째 보고예요.")
    await unheard.add("둘째 보고예요.")

    assert await _texts(unheard) == ["첫째 보고예요.", "둘째 보고예요."]


async def test_a_told_report_is_discarded(unheard: UnheardReportService) -> None:
    await unheard.add("첫째 보고예요.")
    await unheard.add("둘째 보고예요.")
    first, _second = await unheard.list_reports()

    await unheard.discard([first])

    assert await _texts(unheard) == ["둘째 보고예요."]


async def test_the_setting_is_removed_when_nothing_is_left(
    unheard: UnheardReportService, factory: SessionFactory
) -> None:
    await unheard.add("첫째 보고예요.")
    await unheard.discard(await unheard.list_reports())

    async with session_scope(factory) as session:
        assert await SettingsRepository(session).get(UNHEARD_REPORTS_SETTING_KEY) is None


async def test_only_the_newest_reports_are_kept(unheard: UnheardReportService) -> None:
    for number in range(MAX_UNHEARD_REPORTS + 2):
        await unheard.add(f"보고 {number}")

    texts = await _texts(unheard)

    assert len(texts) == MAX_UNHEARD_REPORTS
    assert texts[0] == "보고 2"
    assert texts[-1] == f"보고 {MAX_UNHEARD_REPORTS + 1}"


async def test_an_old_report_is_not_told_again(
    unheard: UnheardReportService, clock: _Clock
) -> None:
    await unheard.add("오래된 보고예요.")
    clock.advance(days=2)
    await unheard.add("새 보고예요.")
    clock.advance(days=2)

    assert await _texts(unheard) == ["새 보고예요."]


async def test_a_broken_setting_is_read_as_nothing(
    unheard: UnheardReportService, factory: SessionFactory
) -> None:
    broken = [{"text": "시각이 없어요."}, "글만 있어요.", {"text": 3, "at": "2026-12-06"}]
    async with session_scope(factory) as session:
        await SettingsRepository(session).set(UNHEARD_REPORTS_SETTING_KEY, broken)

    assert await unheard.list_reports() == ()


# ── 끝난 작업 알리기 ────────────────────────────────────────


async def _finish_job(factory: SessionFactory, kind: JobKind, status: JobStatus) -> None:
    async with session_scope(factory) as session:
        jobs = JobsRepository(session)
        job = await jobs.create(kind, {REQUESTED_BY_USER_PAYLOAD_KEY: True})
        await jobs.finish(job.id, status)


async def test_a_finished_job_is_spoken_once(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    factory: SessionFactory,
    unheard: UnheardReportService,
) -> None:
    await _finish_job(factory, JobKind.BACKUP, JobStatus.SUCCEEDED)

    await _speak(notices, agent)
    await notices.tick()
    await notices.drain()

    assert synthesizer.texts == [job_phrases.NOTICE_BACKUP_DONE]
    assert await _texts(unheard) == []


async def test_a_job_report_waits_until_the_user_stops_talking(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    factory: SessionFactory,
) -> None:
    await _finish_job(factory, JobKind.MODEL_IMPORT, JobStatus.FAILED)
    await _listening(agent, ListeningState.LISTENING)

    await notices.tick()
    assert synthesizer.texts == []

    await _listening(agent, ListeningState.STANDBY)
    await _speak(notices, agent)
    assert synthesizer.texts == [job_phrases.NOTICE_IMPORT_FAILED]


# ── 듣지 못한 보고를 다음 대화에서 다시 알리기 ──────────────────


async def test_a_report_with_no_gap_is_kept_for_the_next_conversation(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
    clock: _Clock,
) -> None:
    # 사용자가 오래 말하는 동안 맡은 보고는 틈이 없어 말하지 못합니다.
    await _listening(agent, ListeningState.LISTENING)
    notices.announce(_NEWS)
    await notices.tick()
    clock.advance(minutes=11)
    await notices.tick()
    assert synthesizer.texts == []
    assert await _texts(unheard) == [_NEWS]

    # 대화가 없으면 스스로 다시 꺼내지 않습니다.
    await _listening(agent, ListeningState.STANDBY)
    await notices.tick()
    await notices.drain()
    assert synthesizer.texts == []

    # 사용자가 말을 걸면, 그 뒤 틈이 날 때 다시 알리고 지웁니다.
    notices.conversation_started()
    await _speak(notices, agent)
    assert synthesizer.texts == [_RECALLED_NEWS]
    assert await _texts(unheard) == []

    # 한 번 전한 보고를 되풀이하지 않습니다.
    notices.conversation_started()
    await notices.tick()
    await notices.drain()
    assert synthesizer.texts == [_RECALLED_NEWS]


async def test_a_recall_waits_for_the_answer_to_end(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
) -> None:
    await unheard.add(_NEWS)
    await _listening(agent, ListeningState.LISTENING)

    notices.conversation_started()
    await notices.tick()
    assert synthesizer.texts == []

    await _listening(agent, ListeningState.STANDBY)
    await _speak(notices, agent)
    assert synthesizer.texts == [_RECALLED_NEWS]


async def test_a_report_cut_by_the_user_is_told_again_later(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
) -> None:
    notices.announce(_NEWS)
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()
    assert await _texts(unheard) == [_NEWS]

    # 끼어든 말의 대답이 끝난 뒤에 다시 알립니다. 이번에도 끊기면 그대로 적어 둡니다.
    notices.conversation_started()
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()
    assert await _texts(unheard) == [_NEWS]

    notices.conversation_started()
    await _speak(notices, agent)
    assert synthesizer.texts == [_NEWS, _RECALLED_NEWS, _RECALLED_NEWS]
    assert await _texts(unheard) == []


async def test_a_report_the_user_stopped_is_not_told_again(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
) -> None:
    notices.announce(_NEWS)
    await notices.tick()
    await _play(agent, SpeechEndReason.STOPPED)
    await notices.drain()

    notices.conversation_started()
    await notices.tick()
    await notices.drain()

    assert await _texts(unheard) == []
    assert synthesizer.texts == [_NEWS]


async def test_a_report_cut_by_stop_is_not_told_again(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
) -> None:
    # "프라이데이, 그만": 호출어가 보고를 끊고, 이어진 말이 멈춤 명령입니다.
    notices.announce(_NEWS)
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()
    assert await _texts(unheard) == [_NEWS]

    notices.speech_stopped()
    await notices.tick()
    assert await _texts(unheard) == []

    notices.conversation_started()
    await notices.tick()
    await notices.drain()
    assert synthesizer.texts == [_NEWS]


async def test_a_recall_cut_by_stop_is_not_told_again(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
) -> None:
    await unheard.add(_NEWS)
    notices.conversation_started()
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()

    notices.speech_stopped()
    await notices.tick()

    assert await _texts(unheard) == []
    assert synthesizer.texts == [_RECALLED_NEWS]


async def test_stop_long_after_the_cut_keeps_the_report(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    unheard: UnheardReportService,
    clock: _Clock,
) -> None:
    notices.announce(_NEWS)
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()

    # 한참 뒤의 "그만"은 다른 것을 멈추라는 말입니다.
    clock.advance(minutes=1)
    notices.speech_stopped()
    await notices.tick()

    assert await _texts(unheard) == [_NEWS]


async def test_stop_after_another_talk_keeps_the_report(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    unheard: UnheardReportService,
) -> None:
    notices.announce(_NEWS)
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()

    # 보고를 끊고 다른 것을 물었습니다. 그 대답을 멈춘 "그만"으로 보고까지 지우지 않습니다.
    await _listening(agent, ListeningState.LISTENING)
    notices.conversation_started()
    await notices.tick()
    notices.speech_stopped()
    await notices.tick()

    assert await _texts(unheard) == [_NEWS]


async def test_a_notice_for_the_moment_is_not_kept(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    unheard: UnheardReportService,
    clock: _Clock,
) -> None:
    # "곧 PC를 끕니다" 같은 안내는 지나고 나면 뜻이 없습니다.
    notices.announce("예약해 둔 PC 종료 시간입니다. 곧 수행합니다.", is_kept=False)
    await notices.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await notices.drain()
    assert await _texts(unheard) == []

    await _listening(agent, ListeningState.LISTENING)
    notices.announce("예약해 둔 PC 종료 시간입니다. 곧 수행합니다.", is_kept=False)
    clock.advance(minutes=11)
    await notices.tick()
    assert await _texts(unheard) == []


async def test_a_report_made_in_quiet_hours_is_told_when_the_user_talks(
    notices: ScheduleNoticeService,
    quiet: QuietHoursService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    factory: SessionFactory,
    unheard: UnheardReportService,
    clock: _Clock,
) -> None:
    # 조용한 시간에 끝난 작업은 말하지 않고, 기다리다 듣지 못한 보고로 넘어갑니다.
    await _finish_job(factory, JobKind.MODEL_EVAL, JobStatus.SUCCEEDED)
    await notices.tick()
    await notices.drain()
    clock.advance(minutes=11)
    await notices.tick()
    assert synthesizer.texts == []
    assert await _texts(unheard) == [job_phrases.NOTICE_EVAL_DONE]

    # 조용한 시간이어도 사용자가 말을 걸었으면 그 뒤에 알립니다.
    notices.conversation_started()
    await _speak(notices, agent)
    assert synthesizer.texts == [f"아까 전하지 못한 보고입니다. {job_phrases.NOTICE_EVAL_DONE}"]
    assert await _texts(unheard) == []


async def test_several_unheard_reports_are_told_in_one_breath(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
    unheard: UnheardReportService,
) -> None:
    texts = [f"보고 {number}이에요." for number in range(1, 6)]
    for text in texts:
        await unheard.add(text)

    notices.conversation_started()
    await _speak(notices, agent)

    assert synthesizer.texts == [recall_notice(texts)]
    assert await _texts(unheard) == []


async def test_reports_still_waiting_are_kept_when_the_backend_stops(
    notices: ScheduleNoticeService,
    agent: FakeAgentLink,
    unheard: UnheardReportService,
) -> None:
    await _listening(agent, ListeningState.LISTENING)
    notices.announce(_NEWS)
    await notices.tick()

    await notices.aclose()

    assert await _texts(unheard) == [_NEWS]


async def test_nothing_is_kept_without_the_unheard_store(
    app: FastAPI, agent: FakeAgentLink, factory: SessionFactory, clock: _Clock
) -> None:
    plain = ScheduleNoticeService(
        session_factory=factory,
        speech=app.state.speech_service,
        voice=app.state.voice_session_service,
        host=app.state.host_connection_service,
        stream=app.state.status_stream_service,
        alarms=app.state.alarm_service,
        quiet=app.state.quiet_hours_service,
        settings=app.state.settings.alarm,
        now=clock,
    )
    await _listening(agent, ListeningState.LISTENING)
    plain.announce(_NEWS)
    clock.advance(minutes=11)

    plain.conversation_started()
    await plain.tick()

    async with session_scope(factory) as session:
        assert await SettingsRepository(session).get(UNHEARD_REPORTS_SETTING_KEY) is None


# ── 음성 대화와 잇기 ────────────────────────────────────────


async def test_talking_to_friday_brings_back_an_unheard_report(
    app: FastAPI,
    agent: FakeAgentLink,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    factory: SessionFactory,
) -> None:
    store = UnheardReportService(session_factory=factory)
    await store.add(_NEWS)
    own: ScheduleNoticeService = app.state.schedule_notice_service

    # 듣지 못한 보고가 있어도 사용자가 말을 걸기 전에는 꺼내지 않습니다.
    await own.tick()
    await own.drain()
    assert synthesizer.texts == []

    # 사용자가 말을 겁니다(모델 없이 답하는 말). 대답이 끝난 뒤에 듣지 못한 보고를 알립니다.
    await _say_to_friday(app, agent, recognizer, "u1", "다시 말해 줘")
    answered = len(synthesizer.texts)
    assert answered >= 1

    await _speak(own, agent)

    assert synthesizer.texts[answered:] == [_RECALLED_NEWS]
    assert await store.list_reports() == ()
    await own.aclose()


async def test_saying_stop_over_a_report_drops_it(
    app: FastAPI,
    agent: FakeAgentLink,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    factory: SessionFactory,
) -> None:
    store = UnheardReportService(session_factory=factory)
    own: ScheduleNoticeService = app.state.schedule_notice_service
    own.announce(_NEWS)
    await own.tick()
    await _play(agent, SpeechEndReason.BARGE_IN)
    await own.drain()
    assert [report.text for report in await store.list_reports()] == [_NEWS]

    await _say_to_friday(app, agent, recognizer, "u1", "그만")
    await own.tick()
    await own.drain()

    assert await store.list_reports() == ()
    assert _RECALLED_NEWS not in synthesizer.texts
    await own.aclose()
