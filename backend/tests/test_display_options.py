"""
@file test_display_options.py
@description 표시 창 설정 API(UI-12)가 호스트 에이전트에 묻고 바꾸게 하는지, 받아들인 값만 적어 두는지, 적어 둔 값을 다시 붙을 때 알려 주는지 확인합니다.
@module backend.tests.test_display_options

테스트가 호스트 에이전트 노릇을 합니다. 실제 창은 띄우지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.services.display_options_service import (
    CAPTURE_INCLUDED_KEY,
    MARK_MONITOR_KEY,
    OVER_FULLSCREEN_KEY,
    PANELS_ON_TOP_KEY,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import MarkMonitor
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
)
from shared.protocol.host_display import (
    COMMAND_DISPLAY_OPTIONS_SET,
    COMMAND_DISPLAY_OPTIONS_STATUS,
    DisplayOptionsData,
    MonitorSize,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/display"
_KEYS = (OVER_FULLSCREEN_KEY, CAPTURE_INCLUDED_KEY, MARK_MONITOR_KEY, PANELS_ON_TOP_KEY)


def _status(
    *,
    over_fullscreen: bool = False,
    capture_included: bool = False,
    mark_monitor: MarkMonitor = MarkMonitor.PRIMARY,
    panels_on_top: bool = True,
    monitors: tuple[MonitorSize, ...] = (),
) -> DisplayOptionsData:
    """호스트 에이전트가 알리는 상태."""
    return DisplayOptionsData(
        over_fullscreen=over_fullscreen,
        capture_included=capture_included,
        mark_monitor=mark_monitor,
        panels_on_top=panels_on_top,
        monitors=monitors,
    )


@pytest.fixture(autouse=True)
async def _no_remembered_options(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 바꾼 값이 없는 상태에서 시작하고, 끝나면 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        for key in _KEYS:
            await settings.delete(key)


@pytest.fixture
def app(db_engine: AsyncEngine, tmp_path: Path) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, storage=LocalFileStorage(tmp_path))


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http:
        yield http


@pytest.fixture
async def agent(app: FastAPI) -> AsyncIterator[FakeAgentLink]:
    """명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""
    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    yield link
    link.disconnect()
    await serving
    await app.state.display_options_service.aclose()


async def _answer(
    agent: FakeAgentLink, result: BaseModel | None = None, *, error: ControlErrorCode | None = None
) -> dict[str, Any]:
    """호스트 에이전트가 받은 다음 명령에 답하고, 받은 요청을 돌려줍니다."""
    request = await agent.receive()
    if error is not None:
        reply = ControlResult(ok=False, error_code=error, error_detail="시험용 까닭")
    else:
        assert result is not None
        reply = ControlResult(ok=True, data=result.model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, reply, reply_to=request.id)
    return request.payload


async def _stored(db_engine: AsyncEngine, key: str) -> Any:
    async with session_scope(create_session_factory(db_engine)) as session:
        return await SettingsRepository(session).get(key)


# ── 읽기 ─────────────────────────────────────────────────


async def test_options_come_from_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get(_PATH))
    monitors = (
        MonitorSize(width=3840, height=2160),
        MonitorSize(width=2560, height=1600),
        MonitorSize(width=1920, height=1080),
    )
    status = _status(over_fullscreen=True, mark_monitor=MarkMonitor.THIRD, monitors=monitors)
    request = await _answer(agent, status)
    response = await reading

    assert request["command"] == COMMAND_DISPLAY_OPTIONS_STATUS
    assert response.status_code == 200
    # 꽂혀 있는 모니터들의 크기도 함께 알려, 설정 창이 번호와 크기로 고르게 합니다(UX-03).
    assert response.json() == {
        "availability": "ready",
        "over_fullscreen": True,
        "capture_included": False,
        "mark_monitor": "third",
        "panels_on_top": True,
        "monitors": [
            {"width": 3840, "height": 2160},
            {"width": 2560, "height": 1600},
            {"width": 1920, "height": 1080},
        ],
    }


async def test_no_host_agent_is_reported(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == {
        "availability": "host_offline",
        "over_fullscreen": None,
        "capture_included": None,
        "mark_monitor": None,
        "panels_on_top": None,
        "monitors": [],
    }


async def test_an_agent_without_display_windows_is_reported(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get(_PATH))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)

    assert (await reading).json()["availability"] == "unsupported"


async def test_a_failed_reading_is_an_error(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get(_PATH))
    await _answer(agent, error=ControlErrorCode.FAILED)
    response = await reading

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "display_options_change_failed"


# ── 바꾸기 ───────────────────────────────────────────────


async def test_a_changed_option_is_applied_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"over_fullscreen": True}))
    request = await _answer(agent, _status(over_fullscreen=True))
    response = await changing

    # 적은 항목만 호스트 에이전트에 보내고, 받아들인 값을 적어 둡니다.
    assert request["command"] == COMMAND_DISPLAY_OPTIONS_SET
    assert request["arguments"] == {
        "over_fullscreen": True,
        "capture_included": None,
        "mark_monitor": None,
        "panels_on_top": None,
    }
    assert response.status_code == 200
    assert response.json()["over_fullscreen"] is True
    assert await _stored(db_engine, OVER_FULLSCREEN_KEY) is True
    assert await _stored(db_engine, CAPTURE_INCLUDED_KEY) is None
    assert await _stored(db_engine, MARK_MONITOR_KEY) is None


async def test_every_option_can_be_changed_at_once(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    body = {
        "over_fullscreen": False,
        "capture_included": True,
        "mark_monitor": "second",
        "panels_on_top": False,
    }
    changing = asyncio.create_task(client.put(_PATH, json=body))
    status = _status(capture_included=True, mark_monitor=MarkMonitor.SECOND, panels_on_top=False)
    request = await _answer(agent, status)
    response = await changing

    assert request["arguments"] == body
    assert response.json() == {"availability": "ready", **body, "monitors": []}
    # 끈 값도 고른 값이므로 적어 둡니다.
    assert await _stored(db_engine, OVER_FULLSCREEN_KEY) is False
    assert await _stored(db_engine, CAPTURE_INCLUDED_KEY) is True
    assert await _stored(db_engine, MARK_MONITOR_KEY) == "second"
    assert await _stored(db_engine, PANELS_ON_TOP_KEY) is False


@pytest.mark.parametrize(
    "body",
    [
        {"over_fullscreen": "yes"},
        {"over_fullscreen": 1},
        {"capture_included": "true"},
        {"mark_monitor": "fifth"},
        {"mark_monitor": 2},
        {"panels_on_top": "no"},
        {"capture_excluded": True},
    ],
)
async def test_a_value_that_cannot_be_picked_is_refused_before_asking_the_agent(
    client: httpx.AsyncClient, body: dict[str, Any]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422


async def test_changing_needs_the_host_agent(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    response = await client.put(_PATH, json={"capture_included": True})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "host_offline"
    assert await _stored(db_engine, CAPTURE_INCLUDED_KEY) is None


async def test_an_agent_without_display_windows_cannot_change_them(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"mark_monitor": "second"}))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)
    response = await changing

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "display_options_unsupported"
    assert await _stored(db_engine, MARK_MONITOR_KEY) is None


# ── 다시 붙을 때 ─────────────────────────────────────────


async def test_remembered_options_are_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(CAPTURE_INCLUDED_KEY, True)
        await settings.set(MARK_MONITOR_KEY, "second")
        await settings.set(PANELS_ON_TOP_KEY, False)

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    status = _status(capture_included=True, mark_monitor=MarkMonitor.SECOND, panels_on_top=False)
    request = await _answer(link, status)
    await asyncio.sleep(0)

    assert request["command"] == COMMAND_DISPLAY_OPTIONS_SET
    assert request["arguments"] == {
        "over_fullscreen": None,
        "capture_included": True,
        "mark_monitor": "second",
        "panels_on_top": False,
    }
    assert host.is_connected is True
    link.disconnect()
    await serving
    await app.state.display_options_service.aclose()


async def test_a_broken_remembered_value_is_not_sent(
    client: httpx.AsyncClient, app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(OVER_FULLSCREEN_KEY, "yes")
        await settings.set(MARK_MONITOR_KEY, "fifth")

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))

    # 붙은 뒤 처음 받는 명령이 화면이 물은 상태 조회입니다. 모양이 다른 값으로 바꾸라는 명령은 오지 않습니다.
    reading = asyncio.create_task(client.get(_PATH))
    request = await _answer(link, _status())
    await reading

    assert request["command"] == COMMAND_DISPLAY_OPTIONS_STATUS
    link.disconnect()
    await serving
    await app.state.display_options_service.aclose()


async def test_display_options_api_needs_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        responses = [
            await anonymous.get(_PATH),
            await anonymous.put(_PATH, json={"over_fullscreen": True}),
        ]

    assert [response.status_code for response in responses] == [401, 401]
