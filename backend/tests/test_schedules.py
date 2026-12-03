"""
@file test_schedules.py
@description 예약 API(SVC-SCHD)가 알람, 알림, 명령 예약을 만들고 고치고 지우며 다음 시각을 세는지 실제 PostgreSQL로 확인합니다(SC-01, SC-07).
@module backend.tests.test_schedules
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.core.errors import ApiError
from backend.app.schemas.schedules import ScheduleCreateBody, ScheduleWhen
from backend.app.services.schedule_service import ScheduleService
from backend.tests.conftest import AGENT_TOKEN, WEB_TOKEN, build_test_settings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.domain.schedules import Repeat, RunStatus, ScheduleKind, ScheduleTime
from shared.domain.wake_status import WAKE_STATUS_SETTING_KEY, WakeStatus, WakeTimerState
from shared.protocol.host_control import PowerAction
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/schedules"
# 서울의 2026년 12월 3일 목요일 오후 2시 30분.
_NOW = datetime(2026, 12, 3, 5, 30, tzinfo=UTC)

_DAILY_7 = {"repeat": "daily", "at": "07:00:00"}
_ALARM = {"kind": "alarm", "title": "기상", "when": _DAILY_7}
_COMMAND = {
    "kind": "command",
    "title": "뉴스",
    "command": "오늘 아침 주요 뉴스를 찾아 요약해서 읽어 줘",
    "when": _DAILY_7,
}


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(ScheduleRow))


@pytest.fixture(autouse=True)
async def clean_schedules(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """예약은 모두가 함께 쓰므로, 테스트마다 앞뒤로 비웁니다."""
    await _clear(db_engine)
    yield
    await _clear(db_engine)


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    application = create_app(build_test_settings(), engine=db_engine)
    # 지금 시각을 고정한 서비스로 바꿔, 다음 시각을 날짜에 상관없이 확인합니다.
    application.state.schedule_service = ScheduleService(
        session_factory=create_session_factory(db_engine),
        timezone="Asia/Seoul",
        now=lambda: _NOW,
    )
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _create(client: httpx.AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(_PATH, json=body)
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def _error_code(response: httpx.Response) -> str:
    code: str = response.json()["error"]["code"]
    return code


# ── 만들기 ───────────────────────────────────────────────


async def test_an_alarm_is_created_with_its_next_time(client: httpx.AsyncClient) -> None:
    created = await _create(client, _ALARM)

    assert created["kind"] == "alarm"
    assert created["title"] == "기상"
    assert created["command"] is None
    assert created["when"] == {"repeat": "daily", "at": "07:00:00", "on": None, "weekdays": []}
    assert created["is_enabled"] is True
    # 오후 2시 30분에 맞춘 매일 7시는 내일 아침에 처음 돌아옵니다(서울의 7시는 UTC로 전날 22시).
    assert datetime.fromisoformat(created["next_run_at"]) == datetime(2026, 12, 3, 22, tzinfo=UTC)
    assert created["last_run_at"] is None


async def test_an_alarm_wakes_the_pc_by_default_and_other_kinds_do_not(
    client: httpx.AsyncClient,
) -> None:
    alarm = await _create(client, _ALARM)
    reminder = await _create(client, {"kind": "reminder", "title": "회의", "when": _DAILY_7})
    quiet_alarm = await _create(client, {**_ALARM, "wakes_pc": False})

    assert (alarm["wakes_pc"], reminder["wakes_pc"], quiet_alarm["wakes_pc"]) == (
        True,
        False,
        False,
    )
    assert alarm["missed_policy"] == "skip"
    assert alarm["unattended_grade"] == 0


async def test_a_command_schedule_keeps_what_to_do_and_its_limits(
    client: httpx.AsyncClient,
) -> None:
    created = await _create(
        client,
        {
            "kind": "command",
            "title": "뉴스",
            "command": "오늘의 뉴스를 요약해 줘",
            "when": {"repeat": "weekly", "at": "08:00", "weekdays": [0, 2, 4]},
            "wakes_pc": True,
            "shuts_down_after": True,
            "missed_policy": "run",
            "unattended_grade": 1,
        },
    )

    assert created["command"] == "오늘의 뉴스를 요약해 줘"
    assert created["when"]["weekdays"] == [0, 2, 4]
    assert (created["shuts_down_after"], created["missed_policy"]) == (True, "run")
    assert created["unattended_grade"] == 1
    # 목요일 오후이므로 다음은 금요일 8시(UTC로 목요일 23시)입니다.
    assert datetime.fromisoformat(created["next_run_at"]) == datetime(2026, 12, 3, 23, tzinfo=UTC)


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "command", "title": "뉴스", "when": _DAILY_7},
        {"kind": "alarm", "title": "기상", "command": "뉴스 요약", "when": _DAILY_7},
        {"kind": "reminder", "title": "회의", "when": _DAILY_7, "shuts_down_after": True},
        {"kind": "alarm", "title": "기상", "when": _DAILY_7, "unattended_grade": 1},
    ],
)
async def test_command_only_values_must_match_the_kind(
    client: httpx.AsyncClient, body: dict[str, Any]
) -> None:
    response = await client.post(_PATH, json=body)

    assert response.status_code == 422
    assert _error_code(response) == "schedule_invalid"


@pytest.mark.parametrize(
    "body",
    [
        {**_ALARM, "kind": "power"},
        {**_ALARM, "title": "  "},
        {**_ALARM, "when": {"repeat": "once", "at": "07:00"}},
        {**_ALARM, "when": {"repeat": "daily", "at": "07:00", "on": "2026-12-04"}},
        {**_ALARM, "when": {"repeat": "weekly", "at": "07:00"}},
        {**_ALARM, "when": {"repeat": "weekly", "at": "07:00", "weekdays": [7]}},
        {**_ALARM, "when": {"repeat": "daily", "at": "25:00"}},
        {**_ALARM, "when": {"repeat": "daily", "at": "07:00:00+09:00"}},
        {
            "kind": "command",
            "title": "뉴스",
            "command": "요약",
            "when": _DAILY_7,
            "unattended_grade": 3,
        },
    ],
)
async def test_malformed_schedules_are_refused(
    client: httpx.AsyncClient, body: dict[str, Any]
) -> None:
    response = await client.post(_PATH, json=body)

    assert response.status_code == 422
    listed = await client.get(_PATH)
    assert listed.json()["items"] == []


async def test_a_one_time_schedule_in_the_past_is_refused(client: httpx.AsyncClient) -> None:
    passed = {"repeat": "once", "at": "14:00", "on": "2026-12-03"}
    ahead = {"repeat": "once", "at": "15:00", "on": "2026-12-03"}

    refused = await client.post(_PATH, json={**_ALARM, "when": passed})
    created = await _create(client, {**_ALARM, "when": ahead})

    assert (refused.status_code, _error_code(refused)) == (422, "schedule_time_passed")
    assert datetime.fromisoformat(created["next_run_at"]) == datetime(2026, 12, 3, 6, tzinfo=UTC)


async def test_no_more_than_the_limit_can_be_kept(db_engine: AsyncEngine) -> None:
    service = ScheduleService(
        session_factory=create_session_factory(db_engine),
        timezone="Asia/Seoul",
        max_count=2,
        now=lambda: _NOW,
    )
    body = ScheduleCreateBody(
        kind=ScheduleKind.ALARM, title="기상", when=ScheduleWhen(repeat=Repeat.DAILY, at=time(7))
    )
    await service.create_schedule(body)
    await service.create_schedule(body)

    with pytest.raises(ApiError) as raised:
        await service.create_schedule(body)

    assert (raised.value.status_code, raised.value.code) == (409, "schedule_limit_reached")
    assert (await service.list_schedules()).max_count == 2


# ── 보기 ───────────────────────────────────────────────


async def test_schedules_are_listed_soonest_first_with_the_next_wake_time(
    client: httpx.AsyncClient,
) -> None:
    await _create(client, {**_ALARM, "title": "아침", "when": {"repeat": "daily", "at": "07:00"}})
    await _create(
        client,
        {"kind": "reminder", "title": "약", "when": {"repeat": "daily", "at": "15:00"}},
    )
    await _create(client, {**_ALARM, "title": "쉬는 것", "is_enabled": False})
    await _create(client, {**_ALARM, "title": "저녁", "when": {"repeat": "daily", "at": "19:00"}})

    listed = (await client.get(_PATH)).json()

    assert [item["title"] for item in listed["items"]] == ["약", "저녁", "아침", "쉬는 것"]
    # 깨우는 것은 알람뿐이고, 꺼진 알람은 깨우지 않습니다. 가장 이른 것은 저녁 7시(UTC 10시)입니다.
    assert datetime.fromisoformat(listed["next_wake_at"]) == datetime(2026, 12, 3, 10, tzinfo=UTC)
    assert listed["max_count"] == 200


async def test_schedules_can_be_filtered_by_kind(client: httpx.AsyncClient) -> None:
    await _create(client, _ALARM)
    await _create(client, {"kind": "reminder", "title": "회의", "when": _DAILY_7})
    await _create(
        client, {"kind": "command", "title": "뉴스", "command": "요약해 줘", "when": _DAILY_7}
    )

    alarms_and_reminders = await client.get(_PATH, params={"kind": ["alarm", "reminder"]})
    commands = await client.get(_PATH, params={"kind": "command"})
    unknown = await client.get(_PATH, params={"kind": "party"})

    assert {item["kind"] for item in alarms_and_reminders.json()["items"]} == {"alarm", "reminder"}
    assert [item["title"] for item in commands.json()["items"]] == ["뉴스"]
    assert unknown.status_code == 422


async def test_the_list_tells_whether_the_wake_timer_could_be_set(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    factory = create_session_factory(db_engine)

    async def store(value: object) -> None:
        async with session_scope(factory) as session:
            await SettingsRepository(session).set(WAKE_STATUS_SETTING_KEY, value)

    try:
        # 작업 실행기가 알려 온 적이 없으면 모르는 것입니다.
        async with session_scope(factory) as session:
            await SettingsRepository(session).delete(WAKE_STATUS_SETTING_KEY)
        assert (await client.get(_PATH)).json()["wake_timer"] is None

        now = datetime(2026, 12, 3, 9, tzinfo=UTC)
        for state in WakeTimerState:
            await store(WakeStatus(state=state, wake_at=None, updated_at=now).to_setting())
            assert (await client.get(_PATH)).json()["wake_timer"] == state.value

        # 모양이 다른 값은 모르는 것으로 봅니다.
        await store({"state": "dreaming"})
        assert (await client.get(_PATH)).json()["wake_timer"] is None
    finally:
        async with session_scope(factory) as session:
            await SettingsRepository(session).delete(WAKE_STATUS_SETTING_KEY)


async def test_no_wake_time_when_nothing_wakes_the_pc(client: httpx.AsyncClient) -> None:
    await _create(client, {"kind": "reminder", "title": "회의", "when": _DAILY_7})

    assert (await client.get(_PATH)).json()["next_wake_at"] is None


async def test_one_schedule_can_be_read(client: httpx.AsyncClient) -> None:
    created = await _create(client, _ALARM)

    found = await client.get(f"{_PATH}/{created['id']}")
    missing = await client.get(f"{_PATH}/00000000-0000-0000-0000-000000000000")

    assert found.json() == created
    assert (missing.status_code, _error_code(missing)) == (404, "schedule_not_found")


# ── 고치기와 지우기 ─────────────────────────────────────────


async def test_changing_the_time_recomputes_the_next_time(client: httpx.AsyncClient) -> None:
    created = await _create(client, _ALARM)

    response = await client.patch(
        f"{_PATH}/{created['id']}",
        json={"when": {"repeat": "weekdays", "at": "18:30"}, "title": "퇴근"},
    )

    updated = response.json()
    assert response.status_code == 200
    assert (updated["title"], updated["when"]["repeat"]) == ("퇴근", "weekdays")
    assert datetime.fromisoformat(updated["next_run_at"]) == datetime(
        2026, 12, 3, 9, 30, tzinfo=UTC
    )
    # 적지 않은 값은 그대로입니다.
    assert updated["wakes_pc"] is True


async def test_turning_a_schedule_off_and_on(client: httpx.AsyncClient) -> None:
    created = await _create(client, _ALARM)
    path = f"{_PATH}/{created['id']}"

    turned_off = (await client.patch(path, json={"is_enabled": False})).json()
    turned_on = (await client.patch(path, json={"is_enabled": True})).json()

    assert (turned_off["is_enabled"], turned_off["next_run_at"]) == (False, None)
    assert turned_on["next_run_at"] == created["next_run_at"]


async def test_a_passed_one_time_schedule_cannot_be_turned_on_again(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    ahead = {"repeat": "once", "at": "15:00", "on": "2026-12-03"}
    created = await _create(client, {**_ALARM, "when": ahead, "is_enabled": False})
    # 꺼 둔 사이에 시각이 지난 것처럼 날짜를 어제로 돌립니다.
    async with session_scope(create_session_factory(db_engine)) as session:
        row = await session.get(ScheduleRow, created["id"])
        assert row is not None
        row.on_date = datetime(2026, 12, 2, tzinfo=UTC).date()

    response = await client.patch(f"{_PATH}/{created['id']}", json={"is_enabled": True})

    assert (response.status_code, _error_code(response)) == (422, "schedule_time_passed")
    assert (await client.get(f"{_PATH}/{created['id']}")).json()["is_enabled"] is False


async def test_command_only_values_are_checked_when_changing(client: httpx.AsyncClient) -> None:
    alarm = await _create(client, _ALARM)
    command = await _create(
        client, {"kind": "command", "title": "뉴스", "command": "요약해 줘", "when": _DAILY_7}
    )

    on_alarm = await client.patch(f"{_PATH}/{alarm['id']}", json={"command": "뉴스 요약"})
    emptied = await client.patch(f"{_PATH}/{command['id']}", json={"command": None})
    raised = await client.patch(f"{_PATH}/{command['id']}", json={"unattended_grade": 2})
    too_high = await client.patch(f"{_PATH}/{command['id']}", json={"unattended_grade": 3})
    kind = await client.patch(f"{_PATH}/{alarm['id']}", json={"kind": "command"})

    assert (on_alarm.status_code, _error_code(on_alarm)) == (422, "schedule_invalid")
    assert (emptied.status_code, _error_code(emptied)) == (422, "schedule_invalid")
    assert raised.json()["unattended_grade"] == 2
    assert too_high.status_code == 422
    assert kind.status_code == 422


async def test_a_power_schedule_is_listed_and_moved_but_its_action_is_fixed(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    """미뤄 둔 전원 동작(PW-01)은 전원 도구만 만듭니다. 화면에서는 때를 고치거나 지울 수만 있습니다."""
    service: ScheduleService = app.state.schedule_service
    when = ScheduleTime(repeat=Repeat.ONCE, at=time(15, 0), on=date(2026, 12, 3))
    made = await service.create_power_schedule(
        title="PC 종료", action=PowerAction.SHUTDOWN, when=when
    )

    listed = (await client.get(_PATH, params={"kind": "power"})).json()["items"]
    assert [(item["kind"], item["title"], item["command"]) for item in listed] == [
        ("power", "PC 종료", "shutdown")
    ]
    assert (listed[0]["wakes_pc"], listed[0]["missed_policy"]) == (False, "skip")

    # 화면에서는 전원 예약을 만들 수 없고, 동작을 다른 글로 바꿀 수도 없습니다.
    created = await client.post(_PATH, json={"kind": "power", "title": "끄기", "when": _DAILY_7})
    changed = await client.patch(f"{_PATH}/{made.id}", json={"command": "format c:"})
    assert created.status_code == 422
    assert (changed.status_code, _error_code(changed)) == (422, "schedule_invalid")

    # 때를 미루거나 지우는 것은 됩니다.
    later = {"repeat": "once", "at": "16:00:00", "on": "2026-12-03"}
    moved = await client.patch(f"{_PATH}/{made.id}", json={"when": later})
    assert moved.json()["next_run_at"] == "2026-12-03T07:00:00Z"
    assert (await client.delete(f"{_PATH}/{made.id}")).status_code == 204


async def test_a_schedule_is_deleted(client: httpx.AsyncClient) -> None:
    created = await _create(client, _ALARM)
    path = f"{_PATH}/{created['id']}"

    deleted = await client.delete(path)
    again = await client.delete(path)
    patched = await client.patch(path, json={"title": "없음"})

    assert deleted.status_code == 204
    assert (again.status_code, _error_code(again)) == (404, "schedule_not_found")
    assert patched.status_code == 404
    assert (await client.get(_PATH)).json()["items"] == []


async def test_schedules_survive_a_restart(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    created = await _create(client, _ALARM)

    # 백엔드를 새로 띄워도 같은 예약이 그대로 있습니다(SC-07).
    restarted = create_app(build_test_settings(), engine=db_engine)
    transport = httpx.ASGITransport(app=restarted)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as fresh:
        listed = (await fresh.get(_PATH)).json()

    assert [item["id"] for item in listed["items"]] == [created["id"]]
    assert listed["items"][0]["when"] == created["when"]


# ── 마지막 수행과 지금 실행 ────────────────────────────────────


async def _clear_runs(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(ScheduleRunRow))


@pytest.fixture
async def clean_runs(db_engine: AsyncEngine) -> AsyncIterator[None]:
    await _clear_runs(db_engine)
    yield
    await _clear_runs(db_engine)


async def _add_run(db_engine: AsyncEngine, schedule: dict[str, Any], **values: Any) -> None:
    """예약이 한 번 돌아온 수행 기록을 넣습니다."""
    defaults: dict[str, Any] = {
        "schedule_id": uuid.UUID(schedule["id"]),
        "kind": schedule["kind"],
        "title": schedule["title"],
        "expected_at": _NOW,
        "status": RunStatus.SUCCEEDED.value,
    }
    async with session_scope(create_session_factory(db_engine)) as session:
        await SchedulesRepository(session).add_run(ScheduleRunRow(**{**defaults, **values}))


@pytest.mark.usefixtures("clean_runs")
async def test_a_schedule_shows_how_it_last_went(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    news = await _create(client, {**_COMMAND, "title": "아침 뉴스 요약"})
    alarm = await _create(client, _ALARM)
    yesterday = _NOW - timedelta(days=1)
    await _add_run(
        db_engine, news, expected_at=yesterday, created_at=yesterday, result_summary="어제의 요약"
    )
    await _add_run(
        db_engine,
        news,
        status=RunStatus.MISSED.value,
        was_missed=True,
        finished_at=_NOW,
        created_at=_NOW,
    )

    listed = {item["id"]: item for item in (await client.get(_PATH)).json()["items"]}
    one = (await client.get(f"{_PATH}/{news['id']}")).json()
    renamed = (await client.patch(f"{_PATH}/{news['id']}", json={"title": "뉴스"})).json()

    # 가장 나중에 돌아온 것 하나만 싣습니다. 돌아온 적이 없으면 비어 있습니다.
    expected = {
        "status": "missed",
        "was_missed": True,
        "expected_at": "2026-12-03T05:30:00Z",
        "finished_at": "2026-12-03T05:30:00Z",
        "result_summary": None,
    }
    assert listed[news["id"]]["last_run"] == expected
    assert listed[alarm["id"]]["last_run"] is None
    assert (one["last_run"], renamed["last_run"]) == (expected, expected)
    assert news["last_run"] is None


@pytest.mark.usefixtures("clean_runs")
async def test_a_command_schedule_is_run_once_right_now(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    body = {**_COMMAND, "title": "아침 뉴스 요약", "unattended_grade": 1, "shuts_down_after": True}
    news = await _create(client, body)
    path = f"{_PATH}/{news['id']}/run"

    started = await client.post(path)
    again = await client.post(path)

    assert started.status_code == 202
    assert (again.status_code, _error_code(again)) == (409, "schedule_already_waiting")
    async with session_scope(create_session_factory(db_engine)) as session:
        [run] = await SchedulesRepository(session).list_runs()
    assert str(run.id) == started.json()["run_id"]
    assert (run.kind, run.title, run.command) == ("command", "아침 뉴스 요약", news["command"])
    assert (run.status, run.was_missed, run.expected_at) == ("pending", False, _NOW)
    # 허락한 등급은 그대로 따르고, PC 앞에서 시킨 것이므로 끝나도 끄지 않습니다.
    assert (run.unattended_grade, run.shuts_down_after) == (1, False)

    # 다음에 돌아오는 시각은 그대로이고, 기다리는 것이 마지막 수행으로 보입니다.
    after = (await client.get(f"{_PATH}/{news['id']}")).json()
    assert after["next_run_at"] == news["next_run_at"]
    assert after["last_run"]["status"] == "pending"


@pytest.mark.usefixtures("clean_runs")
async def test_only_command_schedules_can_be_run_right_now(client: httpx.AsyncClient) -> None:
    alarm = await _create(client, _ALARM)

    not_command = await client.post(f"{_PATH}/{alarm['id']}/run")
    missing = await client.post(f"{_PATH}/{uuid.uuid4()}/run")

    assert (not_command.status_code, _error_code(not_command)) == (422, "schedule_not_runnable")
    assert (missing.status_code, _error_code(missing)) == (404, "schedule_not_found")


# ── 권한 ───────────────────────────────────────────────


async def test_the_web_service_token_is_required(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        no_token = await anonymous.get(_PATH)
        as_agent = await anonymous.post(
            _PATH, json=_ALARM, headers={"Authorization": build_authorization_value(AGENT_TOKEN)}
        )

    assert (no_token.status_code, as_agent.status_code) == (401, 401)
