"""
@file test_startup.py
@description 자동 시작 API(UI-18)가 호스트 에이전트에 묻고 시키는지, 시작할 때의 모드를 적어 두고 첫 설정을 마친 뒤에만 입히는지 확인합니다.
@module backend.tests.test_startup

테스트가 호스트 에이전트 노릇을 합니다. 실제 작업 스케줄러와 전원 설정은 건드리지 않습니다.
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
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY
from backend.app.services.startup_service import START_MODE_SETTING_KEY, StartupService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import ScreenMode
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
)
from shared.protocol.host_listening import COMMAND_LISTENING_SET
from shared.protocol.host_startup import (
    COMMAND_STARTUP_SET,
    COMMAND_STARTUP_STATUS,
    StartupStatusData,
    SwitchState,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_STATUS = StartupStatusData(
    autostart=SwitchState.ON, wake_timers=SwitchState.OFF, auto_login=SwitchState.UNKNOWN
)
_KEYS = (START_MODE_SETTING_KEY, SETUP_COMPLETED_SETTING_KEY)


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        for key in _KEYS:
            await settings.delete(key)


@pytest.fixture(autouse=True)
async def _clean_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 모드를 고른 적이 없고 첫 설정을 마치지 않은 상태에서 시작하고, 끝나면 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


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
    await app.state.audio_device_service.aclose()


async def _answer(
    agent: FakeAgentLink, result: BaseModel | None = None, *, error: ControlErrorCode | None = None
) -> dict[str, Any]:
    """
    호스트 에이전트가 받은 다음 명령에 답하고, 받은 요청을 돌려줍니다.

    붙자마자 백엔드가 적어 둔 듣기 설정(listening.set)을 알리기도 합니다. 그 명령은 이 시험이 보는 것이
    아니므로 받지 않는다고 답하고 건너뜁니다. 건너뛰지 않으면 어느 쪽이 먼저 오느냐에 따라 시험이 가끔 깨졌습니다.
    """
    request = await agent.receive()
    while request.payload["command"] == COMMAND_LISTENING_SET:
        refused = ControlResult(
            ok=False, error_code=ControlErrorCode.UNSUPPORTED, error_detail="시험에서 받지 않음"
        )
        await agent.send(KIND_CONTROL_RESULT, refused, reply_to=request.id)
        request = await agent.receive()
    if error is not None:
        reply = ControlResult(ok=False, error_code=error, error_detail="시험용 까닭")
    else:
        assert result is not None
        reply = ControlResult(ok=True, data=result.model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, reply, reply_to=request.id)
    return request.payload


async def _set(db_engine: AsyncEngine, key: str, value: str) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(key, value)


def _screen_mode(app: FastAPI) -> ScreenMode:
    mode: ScreenMode = app.state.display_service.status.mode
    return mode


async def test_status_comes_from_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get("/startup"))
    request = await _answer(agent, _STATUS)
    response = await reading

    assert request["command"] == COMMAND_STARTUP_STATUS
    assert response.status_code == 200
    assert response.json() == {
        "availability": "ready",
        "autostart": "on",
        "wake_timers": "off",
        "auto_login": "unknown",
        # 고른 적이 없으면 트레이에서 기다리는 모드입니다.
        "start_mode": "minimized",
    }


async def test_no_host_agent_still_tells_the_start_mode(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    await _set(db_engine, START_MODE_SETTING_KEY, "maximized")

    response = await client.get("/startup")

    assert response.status_code == 200
    assert response.json() == {
        "availability": "host_offline",
        "autostart": "unknown",
        "wake_timers": "unknown",
        "auto_login": "unknown",
        "start_mode": "maximized",
    }


async def test_an_agent_that_is_not_on_windows_is_reported(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get("/startup"))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)
    response = await reading

    assert response.status_code == 200
    assert response.json()["availability"] == "unsupported"


async def test_windows_settings_are_changed_by_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    changed = _STATUS.model_copy(update={"wake_timers": SwitchState.ON})

    changing = asyncio.create_task(client.put("/startup", json={"wake_timers": True}))
    request = await _answer(agent, changed)
    response = await changing

    assert request["command"] == COMMAND_STARTUP_SET
    # 적지 않은 자동 시작은 그대로 두라고 보냅니다.
    assert request["arguments"] == {"autostart": None, "wake_timers": True}
    assert response.status_code == 200
    assert response.json()["wake_timers"] == "on"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (ControlErrorCode.FAILED, 502, "startup_change_failed"),
        (ControlErrorCode.UNSUPPORTED, 409, "startup_unsupported"),
    ],
)
async def test_a_refused_change_is_an_error(
    client: httpx.AsyncClient,
    agent: FakeAgentLink,
    error: ControlErrorCode,
    status_code: int,
    code: str,
) -> None:
    changing = asyncio.create_task(client.put("/startup", json={"autostart": False}))
    await _answer(agent, error=error)
    response = await changing

    assert response.status_code == status_code
    assert response.json()["error"]["code"] == code


async def test_changing_windows_settings_needs_the_host_agent(client: httpx.AsyncClient) -> None:
    response = await client.put("/startup", json={"autostart": True})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "host_offline"


async def test_start_mode_is_kept_without_the_host_agent(client: httpx.AsyncClient) -> None:
    # 시작할 때의 모드는 백엔드가 적어 두므로 호스트 에이전트가 없어도 바뀝니다.
    response = await client.put("/startup", json={"start_mode": "maximized"})

    assert response.status_code == 200
    assert response.json()["start_mode"] == "maximized"
    assert (await client.get("/startup")).json()["start_mode"] == "maximized"


async def test_an_unknown_mode_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.put("/startup", json={"start_mode": "fullscreen"})

    assert response.status_code == 422


async def test_boot_mode_waits_for_the_first_setup(app: FastAPI, db_engine: AsyncEngine) -> None:
    service: StartupService = app.state.startup_service

    # 첫 설정을 마치기 전에는 화면 모드를 건드리지 않습니다.
    await _set(db_engine, START_MODE_SETTING_KEY, "minimized")
    assert await service.read_boot_mode() is None

    # 마친 뒤에는 고른 모드로, 고른 적이 없으면 최소화·음성 모드로 시작합니다.
    await _set(db_engine, SETUP_COMPLETED_SETTING_KEY, "2026-12-05T10:00:00+00:00")
    assert await service.read_boot_mode() is ScreenMode.MINIMIZED
    await _set(db_engine, START_MODE_SETTING_KEY, "maximized")
    assert await service.read_boot_mode() is ScreenMode.MAXIMIZED


async def test_boot_mode_is_applied_when_the_backend_starts(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    await _set(db_engine, SETUP_COMPLETED_SETTING_KEY, "2026-12-05T10:00:00+00:00")

    assert _screen_mode(app) is ScreenMode.MAXIMIZED
    async with app.router.lifespan_context(app):
        assert _screen_mode(app) is ScreenMode.MINIMIZED


async def test_the_backend_starts_without_the_database() -> None:
    unreachable = create_app(build_test_settings())
    service: StartupService = unreachable.state.startup_service

    # DB에 닿지 못해도 백엔드는 뜨고, 화면 모드는 그대로 둡니다.
    assert await service.read_boot_mode() is None
    async with unreachable.router.lifespan_context(unreachable):
        assert _screen_mode(unreachable) is ScreenMode.MAXIMIZED


async def test_startup_api_needs_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        responses = [
            await anonymous.get("/startup"),
            await anonymous.put("/startup", json={"start_mode": "maximized"}),
        ]

    assert [response.status_code for response in responses] == [401, 401]
