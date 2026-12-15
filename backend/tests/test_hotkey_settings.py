"""
@file test_hotkey_settings.py
@description 전역 단축키 API(UI-19)가 호스트 에이전트에 묻고 바꾸게 하는지, 잡지 못한 키는 적어 두지 않는지, 적어 둔 키를 다시 붙을 때 알려 주는지 확인합니다.
@module backend.tests.test_hotkey_settings

테스트가 호스트 에이전트 노릇을 합니다. 실제 단축키는 등록하지 않습니다.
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
from backend.app.services.hotkey_settings_service import hotkey_setting_key
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
)
from shared.protocol.host_hotkeys import (
    COMMAND_HOTKEYS_SET,
    COMMAND_HOTKEYS_STATUS,
    HotkeyAction,
    HotkeyEntry,
    HotkeysStatusData,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

# 첫 설정 전이면 붙자마자 호출 연습을 켜라는 명령이 먼저 오므로, 마친 상태에서 봅니다.
pytestmark = [pytest.mark.db, pytest.mark.usefixtures("setup_completed")]

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_DEFAULTS = {
    HotkeyAction.CALL: "ctrl+alt+f",
    HotkeyAction.MUTE: "ctrl+alt+m",
    HotkeyAction.STOP: "ctrl+alt+backspace",
    HotkeyAction.SCREEN_MODE: "ctrl+alt+h",
    HotkeyAction.PANELS: "ctrl+alt+p",
}


def _status(**changed: str) -> HotkeysStatusData:
    """호스트 에이전트가 알리는 상태. 이름으로 준 일만 키를 바꿉니다."""
    keys = {**_DEFAULTS, **{HotkeyAction(name): value for name, value in changed.items()}}
    return HotkeysStatusData(
        entries=tuple(
            HotkeyEntry(action=action, keys=value, is_registered=value != "")
            for action, value in keys.items()
        )
    )


@pytest.fixture(autouse=True)
async def _no_remembered_hotkeys(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 바꾼 단축키가 없는 상태에서 시작하고, 끝나면 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        for action in HotkeyAction:
            await settings.delete(hotkey_setting_key(action))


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
    await app.state.hotkey_settings_service.aclose()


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


async def _stored(db_engine: AsyncEngine, action: HotkeyAction) -> Any:
    async with session_scope(create_session_factory(db_engine)) as session:
        return await SettingsRepository(session).get(hotkey_setting_key(action))


async def test_hotkeys_come_from_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get("/settings/hotkeys"))
    request = await _answer(agent, _status())
    response = await reading

    assert request["command"] == COMMAND_HOTKEYS_STATUS
    assert response.status_code == 200
    assert response.json() == {
        "availability": "ready",
        "hotkeys": [
            {"action": "call", "keys": "ctrl+alt+f", "is_registered": True},
            {"action": "mute", "keys": "ctrl+alt+m", "is_registered": True},
            {"action": "stop", "keys": "ctrl+alt+backspace", "is_registered": True},
            {"action": "screen_mode", "keys": "ctrl+alt+h", "is_registered": True},
            {"action": "panels", "keys": "ctrl+alt+p", "is_registered": True},
        ],
    }


async def test_no_host_agent_is_reported(client: httpx.AsyncClient) -> None:
    response = await client.get("/settings/hotkeys")

    assert response.status_code == 200
    assert response.json() == {"availability": "host_offline", "hotkeys": []}


async def test_an_agent_without_hotkeys_is_reported(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get("/settings/hotkeys"))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)

    assert (await reading).json() == {"availability": "unsupported", "hotkeys": []}


async def test_a_changed_hotkey_is_registered_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(
        client.put("/settings/hotkeys", json={"action": "mute", "keys": " Ctrl + Shift + M "})
    )
    request = await _answer(agent, _status(mute="ctrl+shift+m"))
    response = await changing

    # 정해진 꼴로 고쳐 호스트 에이전트에 보내고, 잡은 키를 적어 둡니다.
    assert request["command"] == COMMAND_HOTKEYS_SET
    assert request["arguments"] == {"keys": {"mute": "ctrl+shift+m"}}
    assert response.status_code == 200
    assert response.json()["hotkeys"][1] == {
        "action": "mute",
        "keys": "ctrl+shift+m",
        "is_registered": True,
    }
    assert await _stored(db_engine, HotkeyAction.MUTE) == "ctrl+shift+m"


async def test_a_key_the_agent_could_not_take_is_not_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(
        client.put("/settings/hotkeys", json={"action": "mute", "keys": "ctrl+alt+p"})
    )
    # 호스트 에이전트는 잡지 못한 키를 바꾸지 않고 옛 키를 그대로 알립니다.
    await _answer(agent, _status())
    response = await changing

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "hotkey_taken"
    assert await _stored(db_engine, HotkeyAction.MUTE) is None


async def test_a_hotkey_can_be_removed(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(
        client.put("/settings/hotkeys", json={"action": "call", "keys": ""})
    )
    request = await _answer(agent, _status(call=""))
    response = await changing

    assert request["arguments"] == {"keys": {"call": ""}}
    assert response.json()["hotkeys"][0] == {"action": "call", "keys": "", "is_registered": False}
    assert await _stored(db_engine, HotkeyAction.CALL) == ""


@pytest.mark.parametrize(
    ("body", "code"),
    [
        # 긴급 정지는 비워 둘 수 없습니다.
        ({"action": "stop", "keys": ""}, "hotkey_required"),
        # 보조 키 없이 키 하나만 쓸 수 없습니다.
        ({"action": "mute", "keys": "m"}, "hotkey_invalid"),
        ({"action": "mute", "keys": "ctrl+alt"}, "hotkey_invalid"),
        ({"action": "mute", "keys": "ctrl+alt+m+n"}, "hotkey_invalid"),
    ],
)
async def test_a_bad_key_is_refused_before_asking_the_agent(
    client: httpx.AsyncClient, body: dict[str, str], code: str
) -> None:
    response = await client.put("/settings/hotkeys", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


async def test_an_unknown_action_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.put("/settings/hotkeys", json={"action": "menu", "keys": "ctrl+alt+k"})

    assert response.status_code == 422


async def test_changing_needs_the_host_agent(client: httpx.AsyncClient) -> None:
    response = await client.put("/settings/hotkeys", json={"action": "mute", "keys": "ctrl+alt+p"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "host_offline"


async def test_an_agent_without_hotkeys_cannot_change_them(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    changing = asyncio.create_task(
        client.put("/settings/hotkeys", json={"action": "mute", "keys": "ctrl+alt+p"})
    )
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)
    response = await changing

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "hotkeys_unsupported"


async def test_remembered_hotkeys_are_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(hotkey_setting_key(HotkeyAction.MUTE), "ctrl+shift+m")
        await settings.set(hotkey_setting_key(HotkeyAction.CALL), "")

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    # 그 사이에 다른 프로그램이 키를 잡아 등록하지 못해도 연결은 그대로입니다.
    request = await _answer(link, _status(call=""))
    await asyncio.sleep(0)

    assert request["command"] == COMMAND_HOTKEYS_SET
    assert request["arguments"] == {"keys": {"call": "", "mute": "ctrl+shift+m"}}
    assert host.is_connected is True
    link.disconnect()
    await serving
    await app.state.hotkey_settings_service.aclose()


async def test_nothing_is_sent_when_no_hotkey_was_ever_changed(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    # 붙은 뒤 처음 받는 명령이 화면이 물은 상태 조회입니다. 바꾸라는 명령이 앞서 오지 않습니다.
    reading = asyncio.create_task(client.get("/settings/hotkeys"))
    request = await _answer(agent, _status())
    await reading

    assert request["command"] == COMMAND_HOTKEYS_STATUS


async def test_hotkeys_api_needs_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        responses = [
            await anonymous.get("/settings/hotkeys"),
            await anonymous.put("/settings/hotkeys", json={"action": "mute", "keys": "ctrl+alt+p"}),
        ]

    assert [response.status_code for response in responses] == [401, 401]
