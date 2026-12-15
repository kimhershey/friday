"""
@file test_audio_devices.py
@description 소리 장치 API(UI-18)가 호스트 에이전트에 묻고 시키는지, 고른 장치를 적어 두고 다시 붙을 때 알려 주는지 확인합니다.
@module backend.tests.test_audio_devices

테스트가 호스트 에이전트 노릇을 합니다. 실제 소리 장치는 건드리지 않습니다.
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
from backend.app.services.audio_device_service import (
    AUDIO_INPUT_SETTING_KEY,
    AUDIO_OUTPUT_SETTING_KEY,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.protocol.host_audio import (
    COMMAND_AUDIO_SELECT,
    COMMAND_AUDIO_STATUS,
    COMMAND_AUDIO_TEST_TONE,
    AudioStatusData,
    AudioTestToneData,
)
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

# 첫 설정 전이면 붙자마자 호출 연습을 켜라는 명령이 먼저 오므로, 마친 상태에서 봅니다.
pytestmark = [pytest.mark.db, pytest.mark.usefixtures("setup_completed")]

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_STATUS = AudioStatusData(
    inputs=["마이크 A, MME", "마이크 B, MME"],
    outputs=["스피커 A, MME"],
    input="",
    output="스피커 A, MME",
    microphone_open=True,
    microphone_level=120,
)


@pytest.fixture(autouse=True)
async def _no_remembered_devices(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 고른 장치가 없는 상태에서 시작하고, 끝나면 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.delete(AUDIO_INPUT_SETTING_KEY)
        await settings.delete(AUDIO_OUTPUT_SETTING_KEY)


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
    """호스트 에이전트가 받은 다음 명령에 답하고, 받은 요청을 돌려줍니다."""
    request = await agent.receive()
    if error is not None:
        reply = ControlResult(ok=False, error_code=error, error_detail="시험용 까닭")
    else:
        assert result is not None
        reply = ControlResult(ok=True, data=result.model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, reply, reply_to=request.id)
    return request.payload


async def _stored(db_engine: AsyncEngine) -> tuple[Any, Any]:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        return (
            await settings.get(AUDIO_INPUT_SETTING_KEY),
            await settings.get(AUDIO_OUTPUT_SETTING_KEY),
        )


async def test_devices_come_from_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get("/audio/devices"))
    request = await _answer(agent, _STATUS)
    response = await reading

    assert request["command"] == COMMAND_AUDIO_STATUS
    assert response.status_code == 200
    assert response.json() == {
        "availability": "ready",
        "inputs": ["마이크 A, MME", "마이크 B, MME"],
        "outputs": ["스피커 A, MME"],
        "input": "",
        "output": "스피커 A, MME",
        "microphone_open": True,
        "microphone_level": 120,
    }


async def test_no_host_agent_is_an_answer_not_an_error(client: httpx.AsyncClient) -> None:
    response = await client.get("/audio/devices")

    assert response.status_code == 200
    assert response.json()["availability"] == "host_offline"
    assert response.json()["inputs"] == []


async def test_an_agent_without_sound_is_reported(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    # 소리 장치 없이 도는 호스트 에이전트는 이 명령을 모릅니다.
    reading = asyncio.create_task(client.get("/audio/devices"))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)
    response = await reading

    assert response.status_code == 200
    assert response.json()["availability"] == "no_audio"


async def test_a_choice_is_sent_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changed = _STATUS.model_copy(update={"input": "마이크 B, MME"})

    selecting = asyncio.create_task(client.put("/audio/devices", json={"input": "마이크 B, MME"}))
    request = await _answer(agent, changed)
    response = await selecting

    assert request["command"] == COMMAND_AUDIO_SELECT
    # 적지 않은 스피커는 그대로 두라고 보냅니다.
    assert request["arguments"] == {"input": "마이크 B, MME", "output": None}
    assert response.status_code == 200
    assert response.json()["input"] == "마이크 B, MME"
    assert await _stored(db_engine) == ("마이크 B, MME", None)


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (ControlErrorCode.INVALID_ARGUMENTS, 422, "audio_device_unknown"),
        (ControlErrorCode.FAILED, 502, "audio_device_failed"),
        (ControlErrorCode.UNSUPPORTED, 409, "audio_unavailable"),
    ],
)
async def test_a_refused_choice_is_not_remembered(
    client: httpx.AsyncClient,
    agent: FakeAgentLink,
    db_engine: AsyncEngine,
    error: ControlErrorCode,
    status_code: int,
    code: str,
) -> None:
    selecting = asyncio.create_task(client.put("/audio/devices", json={"input": "없는 마이크"}))
    await _answer(agent, error=error)
    response = await selecting

    assert response.status_code == status_code
    assert response.json()["error"]["code"] == code
    assert await _stored(db_engine) == (None, None)


async def test_choosing_without_a_host_agent_fails(client: httpx.AsyncClient) -> None:
    response = await client.put("/audio/devices", json={"output": ""})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "host_offline"


async def test_test_tone_is_played_by_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    playing = asyncio.create_task(client.post("/audio/test-tone"))
    request = await _answer(agent, AudioTestToneData(seconds=0.62))
    response = await playing

    assert request["command"] == COMMAND_AUDIO_TEST_TONE
    assert response.status_code == 200
    assert response.json() == {"seconds": 0.62}


async def test_remembered_devices_are_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(AUDIO_INPUT_SETTING_KEY, "마이크 B, MME")
        await settings.set(AUDIO_OUTPUT_SETTING_KEY, "")

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    # 장치가 그 사이에 사라져 호스트 에이전트가 받지 않아도 연결은 그대로입니다.
    request = await _answer(link, error=ControlErrorCode.INVALID_ARGUMENTS)
    await asyncio.sleep(0)

    assert request["command"] == COMMAND_AUDIO_SELECT
    assert request["arguments"] == {"input": "마이크 B, MME", "output": ""}
    assert host.is_connected is True
    link.disconnect()
    await serving
    await app.state.audio_device_service.aclose()


async def test_nothing_is_sent_when_no_device_was_ever_chosen(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    # 붙은 뒤 처음 받는 명령이 화면이 물은 상태 조회입니다. 고르라는 명령이 앞서 오지 않습니다.
    reading = asyncio.create_task(client.get("/audio/devices"))
    request = await _answer(agent, _STATUS)
    await reading

    assert request["command"] == COMMAND_AUDIO_STATUS


async def test_audio_api_needs_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        responses = [
            await anonymous.get("/audio/devices"),
            await anonymous.put("/audio/devices", json={"input": ""}),
            await anonymous.post("/audio/test-tone"),
        ]

    assert [response.status_code for response in responses] == [401, 401, 401]
