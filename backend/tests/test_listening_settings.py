"""
@file test_listening_settings.py
@description 듣기 설정 API(UI-06)가 호스트 에이전트에 묻고 바꾸게 하는지, 받아들인 값만 적어 두는지, 적어 둔 값을 다시 붙을 때 알려 주는지 확인합니다.
@module backend.tests.test_listening_settings

테스트가 호스트 에이전트 노릇을 합니다. 실제 마이크는 쓰지 않습니다.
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
from backend.app.services.listening_settings_service import (
    FOLLOW_UP_KEY,
    MATCH_KEY,
    OTHER_SOUNDS_KEY,
    SENSITIVITY_KEY,
    SPEECH_END_KEY,
    THRESHOLD_KEY,
)
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.listening import (
    WakeMatch,
    WakeReadiness,
    WakeSensitivity,
    speech_threshold,
)
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
)
from shared.protocol.host_listening import (
    COMMAND_LISTENING_SET,
    COMMAND_LISTENING_STATUS,
    ListeningStatusData,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

# 첫 설정 전이면 붙자마자 호출 연습을 켜라는 명령이 먼저 오므로, 마친 상태에서 봅니다.
pytestmark = [pytest.mark.db, pytest.mark.usefixtures("setup_completed")]

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/listening"


def _status(
    sensitivity: WakeSensitivity = WakeSensitivity.NORMAL, follow_up: float = 8.0
) -> ListeningStatusData:
    """호스트 에이전트가 알리는 상태."""
    return ListeningStatusData(
        wake_sensitivity=sensitivity,
        follow_up_seconds=follow_up,
        speech_threshold=speech_threshold(0.5, sensitivity),
        wake_match=WakeMatch.STRICT,
    )


@pytest.fixture(autouse=True)
async def _no_remembered_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 바꾼 값이 없는 상태에서 시작하고, 끝나면 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.delete(SENSITIVITY_KEY)
        await settings.delete(FOLLOW_UP_KEY)
        await settings.delete(OTHER_SOUNDS_KEY)
        await settings.delete(SPEECH_END_KEY)
        await settings.delete(THRESHOLD_KEY)
        await settings.delete(MATCH_KEY)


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
    await app.state.listening_settings_service.aclose()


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


async def test_settings_come_from_the_host_agent(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get(_PATH))
    request = await _answer(agent, _status(WakeSensitivity.HIGH, 12.0))
    response = await reading

    assert request["command"] == COMMAND_LISTENING_STATUS
    assert response.status_code == 200
    assert response.json() == {
        "availability": "ready",
        "wake_sensitivity": "high",
        "follow_up_seconds": 12.0,
        "follow_up_choices": [0, 5, 8, 12],
        "lowers_other_sounds": None,
        "speech_threshold": 0.35,
        "speech_threshold_range": [0.2, 0.8],
        "wake_match": "strict",
        "wake_readiness": "ready",
        "adapts_speech_end": None,
        "speech_end_seconds": None,
    }


async def test_a_wake_model_still_being_prepared_is_reported(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    preparing = _status().model_copy(update={"wake_readiness": WakeReadiness.PREPARING})
    reading = asyncio.create_task(client.get(_PATH))
    await _answer(agent, preparing)

    # 호출어 모델을 내려받는 동안에는 불러도 알아듣지 못하므로 화면이 알 수 있게 내줍니다.
    assert (await reading).json()["wake_readiness"] == "preparing"


async def test_no_host_agent_is_reported(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json()["availability"] == "host_offline"
    assert response.json()["wake_sensitivity"] is None
    assert response.json()["follow_up_seconds"] is None
    assert response.json()["wake_readiness"] is None


async def test_an_agent_without_sound_devices_is_reported(
    client: httpx.AsyncClient, agent: FakeAgentLink
) -> None:
    reading = asyncio.create_task(client.get(_PATH))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)

    assert (await reading).json()["availability"] == "unsupported"


# ── 바꾸기 ───────────────────────────────────────────────


async def test_a_changed_sensitivity_is_applied_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"wake_sensitivity": "high"}))
    request = await _answer(agent, _status(WakeSensitivity.HIGH))
    response = await changing

    # 적은 항목만 호스트 에이전트에 보내고, 받아들인 값을 적어 둡니다.
    assert request["command"] == COMMAND_LISTENING_SET
    assert request["arguments"] == {
        "wake_sensitivity": "high",
        "follow_up_seconds": None,
        "lowers_other_sounds": None,
        "speech_threshold": None,
        "wake_match": None,
        "wake_trial": None,
        "adapts_speech_end": None,
    }
    assert response.status_code == 200
    assert response.json()["wake_sensitivity"] == "high"
    assert await _stored(db_engine, SENSITIVITY_KEY) == "high"
    assert await _stored(db_engine, FOLLOW_UP_KEY) is None


async def test_follow_up_can_be_turned_off(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"follow_up_seconds": 0}))
    request = await _answer(agent, _status(follow_up=0.0))
    response = await changing

    assert request["arguments"] == {
        "wake_sensitivity": None,
        "follow_up_seconds": 0.0,
        "lowers_other_sounds": None,
        "speech_threshold": None,
        "wake_match": None,
        "wake_trial": None,
        "adapts_speech_end": None,
    }
    assert response.json()["follow_up_seconds"] == 0.0
    assert await _stored(db_engine, FOLLOW_UP_KEY) == 0


@pytest.mark.parametrize(
    "body",
    [
        {"wake_sensitivity": "extreme"},
        {"follow_up_seconds": 7},
        {"follow_up_seconds": -1},
        {"threshold": 0.2},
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
    response = await client.put(_PATH, json={"wake_sensitivity": "low"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "host_offline"
    assert await _stored(db_engine, SENSITIVITY_KEY) is None


async def test_an_agent_without_sound_devices_cannot_change_them(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"follow_up_seconds": 5}))
    await _answer(agent, error=ControlErrorCode.UNSUPPORTED)
    response = await changing

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "listening_unsupported"
    assert await _stored(db_engine, FOLLOW_UP_KEY) is None


# ── 다시 붙을 때 ─────────────────────────────────────────


async def test_remembered_settings_are_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(SENSITIVITY_KEY, "low")
        await settings.set(FOLLOW_UP_KEY, 12)

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    request = await _answer(link, _status(WakeSensitivity.LOW, 12.0))
    await asyncio.sleep(0)

    assert request["command"] == COMMAND_LISTENING_SET
    assert request["arguments"] == {
        "wake_sensitivity": "low",
        "follow_up_seconds": 12.0,
        "lowers_other_sounds": None,
        "speech_threshold": None,
        "wake_match": None,
        "wake_trial": None,
        "adapts_speech_end": None,
    }
    assert host.is_connected is True
    link.disconnect()
    await serving
    await app.state.listening_settings_service.aclose()


async def test_a_broken_remembered_value_is_not_sent(
    client: httpx.AsyncClient, app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(SENSITIVITY_KEY, "extreme")
        await settings.set(FOLLOW_UP_KEY, 7)

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))

    # 붙은 뒤 처음 받는 명령이 화면이 물은 상태 조회입니다. 모양이 다른 값으로 바꾸라는 명령은 오지 않습니다.
    reading = asyncio.create_task(client.get(_PATH))
    request = await _answer(link, _status())
    await reading

    assert request["command"] == COMMAND_LISTENING_STATUS
    link.disconnect()
    await serving
    await app.state.listening_settings_service.aclose()


async def test_listening_api_needs_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        responses = [
            await anonymous.get(_PATH),
            await anonymous.put(_PATH, json={"wake_sensitivity": "low"}),
        ]

    assert [response.status_code for response in responses] == [401, 401]


async def test_lowering_other_sounds_is_applied_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    lowered = _status().model_copy(update={"lowers_other_sounds": False})
    changing = asyncio.create_task(client.put(_PATH, json={"lowers_other_sounds": False}))
    request = await _answer(agent, lowered)
    response = await changing

    # 말하는 동안 다른 소리를 낮출지(VR-17)도 호스트 에이전트가 받아들인 뒤에 적어 둡니다.
    assert request["arguments"]["lowers_other_sounds"] is False
    assert response.status_code == 200
    assert response.json()["lowers_other_sounds"] is False
    assert await _stored(db_engine, OTHER_SOUNDS_KEY) is False


async def test_a_pc_that_cannot_lower_other_sounds_does_not_remember_the_choice(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"lowers_other_sounds": True}))
    # 다른 프로그램의 음량을 다룰 수 없는 PC는 그 항목을 비워서 답합니다.
    await _answer(agent, _status())
    response = await changing

    assert response.status_code == 200
    assert response.json()["lowers_other_sounds"] is None
    assert await _stored(db_engine, OTHER_SOUNDS_KEY) is None


async def test_the_remembered_choice_about_other_sounds_is_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(OTHER_SOUNDS_KEY, False)

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    request = await _answer(link, _status())
    await asyncio.sleep(0)

    assert request["command"] == COMMAND_LISTENING_SET
    assert request["arguments"] == {
        "wake_sensitivity": None,
        "follow_up_seconds": None,
        "lowers_other_sounds": False,
        "speech_threshold": None,
        "wake_match": None,
        "wake_trial": None,
        "adapts_speech_end": None,
    }
    link.disconnect()
    await serving
    await app.state.listening_settings_service.aclose()


async def test_adapting_the_end_of_speech_is_applied_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    adapting = _status().model_copy(update={"adapts_speech_end": True, "speech_end_seconds": 0.8})
    changing = asyncio.create_task(client.put(_PATH, json={"adapts_speech_end": True}))
    request = await _answer(agent, adapting)
    response = await changing

    # 말 끝 판단을 말버릇에 맞출지도 호스트 에이전트가 받아들인 뒤에 적어 둡니다.
    assert request["arguments"]["adapts_speech_end"] is True
    assert response.status_code == 200
    assert response.json()["adapts_speech_end"] is True
    assert response.json()["speech_end_seconds"] == 0.8
    assert await _stored(db_engine, SPEECH_END_KEY) is True


async def test_an_agent_that_does_not_know_the_choice_does_not_remember_it(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"adapts_speech_end": True}))
    # 이 기능이 생기기 전의 호스트 에이전트는 그 항목을 비워서 답합니다.
    await _answer(agent, _status())
    response = await changing

    assert response.status_code == 200
    assert response.json()["adapts_speech_end"] is None
    assert await _stored(db_engine, SPEECH_END_KEY) is None


async def test_the_remembered_choice_about_the_end_of_speech_is_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(SPEECH_END_KEY, True)

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    request = await _answer(link, _status())
    await asyncio.sleep(0)

    assert request["command"] == COMMAND_LISTENING_SET
    assert request["arguments"]["adapts_speech_end"] is True
    link.disconnect()
    await serving
    await app.state.listening_settings_service.aclose()


async def test_a_value_that_is_not_a_flag_is_refused(client: httpx.AsyncClient) -> None:
    assert (await client.put(_PATH, json={"adapts_speech_end": "yes"})).status_code == 422

    response = await client.put(_PATH, json={"lowers_other_sounds": "yes"})

    assert response.status_code == 422


# ── 말소리 문턱과 호출어 일치 ─────────────────────────────


async def test_threshold_and_match_are_applied_and_remembered(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    accepted = _status().model_copy(
        update={"wake_sensitivity": None, "speech_threshold": 0.42, "wake_match": WakeMatch.NORMAL}
    )
    changing = asyncio.create_task(
        client.put(_PATH, json={"speech_threshold": 0.42, "wake_match": "normal"})
    )
    request = await _answer(agent, accepted)
    response = await changing

    assert request["arguments"]["speech_threshold"] == 0.42
    assert request["arguments"]["wake_match"] == "normal"
    assert response.status_code == 200
    body = response.json()
    assert (body["speech_threshold"], body["wake_match"], body["wake_sensitivity"]) == (
        0.42,
        "normal",
        None,
    )
    assert body["speech_threshold_range"] == [0.2, 0.8]
    assert await _stored(db_engine, THRESHOLD_KEY) == 0.42
    assert await _stored(db_engine, MATCH_KEY) == "normal"


async def test_choosing_a_preset_remembers_its_threshold(
    client: httpx.AsyncClient, agent: FakeAgentLink, db_engine: AsyncEngine
) -> None:
    changing = asyncio.create_task(client.put(_PATH, json={"wake_sensitivity": "high"}))
    await _answer(agent, _status(WakeSensitivity.HIGH))
    await changing

    # 다시 알릴 때는 숫자가 감도보다 앞서므로, 감도를 골랐어도 그 문턱을 함께 적어 둡니다.
    assert await _stored(db_engine, THRESHOLD_KEY) == 0.35


@pytest.mark.parametrize(
    "body",
    [{"speech_threshold": 0.1}, {"speech_threshold": 0.9}, {"wake_match": "loose"}],
)
async def test_threshold_or_match_that_cannot_be_picked_is_refused(
    client: httpx.AsyncClient, body: dict[str, Any]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422


async def test_remembered_threshold_and_match_are_sent_when_the_agent_connects(
    app: FastAPI, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.set(THRESHOLD_KEY, 0.42)
        await settings.set(MATCH_KEY, "lenient")

    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    request = await _answer(link, _status())
    await asyncio.sleep(0)

    assert request["arguments"]["speech_threshold"] == 0.42
    assert request["arguments"]["wake_match"] == "lenient"
    link.disconnect()
    await serving
    await app.state.listening_settings_service.aclose()


# ── 호출 연습(첫 설정 화면) ─────────────────────────────────────


async def test_wake_trial_is_on_until_the_setup_is_completed(
    client: httpx.AsyncClient, app: FastAPI, db_engine: AsyncEngine
) -> None:
    # 첫 설정을 마치기 전입니다.
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).delete(SETUP_COMPLETED_SETTING_KEY)

    # 1) 붙자마자 호출 연습을 켜라고 합니다. 바꾼 듣기 설정이 없어도 알립니다.
    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    turned_on = await _answer(link, _status())
    await asyncio.sleep(0)

    assert turned_on["command"] == COMMAND_LISTENING_SET
    assert turned_on["arguments"]["wake_trial"] is True

    # 2) 첫 설정을 마치면 호출 연습을 끄라고 합니다.
    completing = asyncio.create_task(client.post("/setup/complete"))
    turned_off = await _answer(link, _status())
    response = await completing

    assert response.status_code == 200
    assert turned_off["command"] == COMMAND_LISTENING_SET
    assert turned_off["arguments"]["wake_trial"] is False
    assert turned_off["arguments"]["follow_up_seconds"] is None
    link.disconnect()
    await serving
    await app.state.listening_settings_service.aclose()


async def test_completing_the_setup_without_the_agent_still_completes(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).delete(SETUP_COMPLETED_SETTING_KEY)

    # 호스트 에이전트가 없어도 마칩니다. 다시 붙을 때 마친 것을 보고 연습을 켜지 않습니다.
    response = await client.post("/setup/complete")

    assert response.status_code == 200
    assert response.json()["completed_at"] is not None
