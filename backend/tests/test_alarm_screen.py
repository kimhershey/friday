"""
@file test_alarm_screen.py
@description 주 화면의 알림 판이 쓰는 API(끄기, 미루기, 결과 카드 닫기)와 결과 카드의 목록을 확인합니다(SC-02~04).
@module backend.tests.test_alarm_screen
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.alarms import (
    EVENT_ALARMS,
    EVENT_SCHEDULE_RESULTS,
    ResultList,
    ResultView,
    RingingList,
)
from backend.app.services.schedule_command_service import ScheduleCommandService
from backend.app.services.schedule_notice_service import ScheduleNoticeService
from backend.app.services.status_stream_service import StatusStreamService
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import AGENT_TOKEN, WEB_TOKEN, build_test_settings
from backend.tests.report_fakes import forget_reports
from harness.engines.scripted import text_script
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_ANSWER = "오늘은 눈 소식이 가장 큰 뉴스예요."


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def app(db_engine: AsyncEngine, engines: ScriptedEngines) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, chat_engines=engines)


@pytest.fixture
async def session_factory(app: FastAPI, db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    await forget_reports(factory)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    yield factory
    await app.state.schedule_command_service.aclose()
    await app.state.schedule_notice_service.aclose()
    await app.state.conversation_service.drain()
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    await forget_reports(factory)


@pytest.fixture
def notices(app: FastAPI) -> ScheduleNoticeService:
    service: ScheduleNoticeService = app.state.schedule_notice_service
    return service


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


@pytest.fixture
def published(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """화면으로 나간 울리는 목록과 결과 목록을 사건의 이름별로 차례로 모읍니다."""
    stream: StatusStreamService = app.state.status_stream_service
    seen: dict[str, list[Any]] = {EVENT_ALARMS: [], EVENT_SCHEDULE_RESULTS: []}
    original = stream.publish

    def spy(name: str, payload: Any, *, keep: bool) -> None:
        if name in seen:
            seen[name].append(payload)
        original(name, payload, keep=keep)

    monkeypatch.setattr(stream, "publish", spy)
    return seen


async def _add(factory: SessionFactory, **values: Any) -> uuid.UUID:
    """방금 울리기 시작한 알람의 수행 기록 하나를 넣습니다."""
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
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


def _error_code(response: httpx.Response) -> str:
    code: str = response.json()["error"]["code"]
    return code


def _result(title: str = "아침 뉴스 요약", **values: Any) -> ResultView:
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "kind": "command",
        "title": title,
        "status": "succeeded",
        "summary": _ANSWER,
        "finished_at": datetime.now(UTC),
    }
    return ResultView(**{**defaults, **values})


# ── 끄기와 미루기 ──────────────────────────────────────────


async def test_the_off_button_turns_off_only_that_one(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    alarm = await _add(session_factory)
    reminder = await _add(session_factory, kind="reminder", title="택배 보내기")

    response = await client.post(f"/alarms/{reminder}/dismiss")

    assert response.status_code == 204
    dismissed = await _get(session_factory, reminder)
    assert dismissed.status == RunStatus.DISMISSED.value
    assert dismissed.finished_at is not None
    assert (await _get(session_factory, alarm)).status == RunStatus.RINGING.value


async def test_the_later_button_puts_off_only_that_one(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    alarm = await _add(session_factory)
    other = await _add(session_factory, title="약 먹기")
    before = datetime.now(UTC)

    by_default = await client.post(f"/alarms/{alarm}/snooze")
    too_long = await client.post(f"/alarms/{other}/snooze", json={"minutes": 600})

    # 시간을 적지 않으면 기본값(5분), 한도를 넘게 청하면 한도(60분)까지만 미룹니다.
    assert (by_default.status_code, by_default.json()) == (200, {"minutes": 5})
    assert (too_long.status_code, too_long.json()) == (200, {"minutes": 60})
    snoozed = await _get(session_factory, alarm)
    assert (snoozed.status, snoozed.snooze_count) == (RunStatus.SNOOZED.value, 1)
    assert snoozed.ring_at is not None
    assert timedelta(minutes=4) < snoozed.ring_at - before < timedelta(minutes=6)


async def test_something_that_is_not_ringing_cannot_be_answered(
    client: httpx.AsyncClient, session_factory: SessionFactory
) -> None:
    snoozed = await _add(session_factory, status=RunStatus.SNOOZED.value)
    command = await _add(session_factory, kind="command", status=RunStatus.RUNNING.value)

    responses = [
        await client.post(f"/alarms/{snoozed}/dismiss"),
        await client.post(f"/alarms/{command}/snooze"),
        await client.post(f"/alarms/{uuid.uuid4()}/dismiss"),
    ]
    bad_minutes = await client.post(f"/alarms/{snoozed}/snooze", json={"minutes": 0})

    for response in responses:
        assert (response.status_code, _error_code(response)) == (404, "alarm_not_ringing")
    assert bad_minutes.status_code == 422
    assert (await _get(session_factory, snoozed)).status == RunStatus.SNOOZED.value
    assert (await _get(session_factory, command)).status == RunStatus.RUNNING.value


async def test_the_screen_hears_about_a_button_press_without_waiting_for_the_next_look(
    client: httpx.AsyncClient,
    notices: ScheduleNoticeService,
    published: dict[str, list[Any]],
    session_factory: SessionFactory,
) -> None:
    alarm = await _add(session_factory)
    # 살피는 간격은 1초입니다. 단추를 누르면 그 간격을 기다리지 않고 바로 다시 살핍니다.
    notices.start()
    await _until(lambda: len(published[EVENT_ALARMS]) == 1)
    started = datetime.now(UTC)

    await client.post(f"/alarms/{alarm}/dismiss")
    await _until(lambda: len(published[EVENT_ALARMS]) == 2)

    lists: list[RingingList] = published[EVENT_ALARMS]
    assert [item.id for item in lists[0].items] == [alarm]
    assert lists[1].items == ()
    assert datetime.now(UTC) - started < timedelta(seconds=0.8)


async def _until(condition: Callable[[], bool], *, seconds: float = 3.0) -> None:
    """조건이 맞을 때까지 잠깐씩 쉬며 기다립니다."""
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.01)


# ── 결과 카드 ─────────────────────────────────────────────


async def test_results_stay_on_the_screen_until_they_are_closed(
    client: httpx.AsyncClient, notices: ScheduleNoticeService, published: dict[str, list[Any]]
) -> None:
    first = _result("사진 백업")
    second = _result("아침 뉴스 요약", status="failed", summary="모델이 준비되지 않았어요.")

    notices.show_result(first)
    notices.show_result(second)
    closed = await client.delete(f"/alarms/results/{first.id}")
    again = await client.delete(f"/alarms/results/{first.id}")

    # 새로 끝난 것부터 보이고, 닫은 것만 빠집니다. 이미 닫은 것을 또 닫아도 오류가 아닙니다.
    assert (closed.status_code, again.status_code) == (204, 204)
    lists: list[ResultList] = published[EVENT_SCHEDULE_RESULTS]
    assert [[item.title for item in shown.items] for shown in lists] == [
        ["사진 백업"],
        ["아침 뉴스 요약", "사진 백업"],
        ["아침 뉴스 요약"],
    ]
    assert notices.results.items == (second,)


async def test_only_the_newest_few_results_are_kept(notices: ScheduleNoticeService) -> None:
    for number in range(7):
        notices.show_result(_result(f"예약 {number}"))

    assert [item.title for item in notices.results.items] == [
        "예약 6",
        "예약 5",
        "예약 4",
        "예약 3",
        "예약 2",
    ]


async def test_a_finished_command_shows_its_result_on_the_screen(
    app: FastAPI,
    engines: ScriptedEngines,
    notices: ScheduleNoticeService,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(_ANSWER))
    commands: ScheduleCommandService = app.state.schedule_command_service
    done = await _add(
        session_factory,
        kind="command",
        title="아침 뉴스 요약",
        command=f"뉴스 요약해 줘 {uuid.uuid4().hex[:8]}",
        ring_at=None,
        status=RunStatus.PENDING.value,
    )

    await commands.tick()
    await commands.drain()

    [shown] = notices.results.items
    assert (shown.id, shown.kind, shown.title) == (done, "command", "아침 뉴스 요약")
    assert (shown.status, shown.summary) == ("succeeded", _ANSWER)

    # 전원 예약은 실패했을 때만 띄웁니다. 호스트 에이전트가 없으면 수행하지 못합니다.
    failed = await _add(
        session_factory,
        kind="power",
        title="PC 종료",
        command="shutdown",
        ring_at=None,
        status=RunStatus.PENDING.value,
    )
    await commands.tick()
    await commands.drain()

    newest = notices.results.items[0]
    assert (newest.id, newest.kind, newest.status) == (failed, "power", "failed")


# ── 권한 ───────────────────────────────────────────────


async def test_the_web_service_token_is_required(
    app: FastAPI, session_factory: SessionFactory
) -> None:
    alarm = await _add(session_factory)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        no_token = await anonymous.post(f"/alarms/{alarm}/dismiss")
        as_agent = await anonymous.delete(
            f"/alarms/results/{alarm}",
            headers={"Authorization": build_authorization_value(AGENT_TOKEN)},
        )

    assert (no_token.status_code, as_agent.status_code) == (401, 401)
    assert (await _get(session_factory, alarm)).status == RunStatus.RINGING.value
