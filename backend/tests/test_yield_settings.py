"""
@file test_yield_settings.py
@description GPU를 양보하는 규칙(양보하는 방식, 양보할 프로그램) API를 실제 PostgreSQL에서 확인합니다(NF-03).
@module backend.tests.test_yield_settings
"""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.yield_settings_service import YieldSettingsService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.yield_policy import (
    MAX_YIELD_PROGRAMS,
    YIELD_POLICY_SETTING_KEY,
    YieldMethod,
    YieldPolicy,
    parse_yield_policy,
)
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_SYSTEM_STATUS,
    KIND_CONTROL_REQUEST,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
    ProcessUsage,
    SystemStatusData,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/yield"
_DEFAULTS = {
    "method": "small_model",
    "methods": ["small_model", "unload"],
    "programs": [],
    "max_programs": MAX_YIELD_PROGRAMS,
}
_GB = 1024**3


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).delete(YIELD_POLICY_SETTING_KEY)


async def _stored(session_factory: SessionFactory) -> YieldPolicy:
    async with session_scope(session_factory) as session:
        return parse_yield_policy(await SettingsRepository(session).get(YIELD_POLICY_SETTING_KEY))


@pytest.fixture(autouse=True)
async def clean_yield_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    await _clear(db_engine)
    yield
    await _clear(db_engine)


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def test_requests_without_service_token_are_refused(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        read = await anonymous.get(_PATH)
        written = await anonymous.put(_PATH, json={"method": "unload"})
        candidates = await anonymous.get(f"{_PATH}/candidates")

    # 권한은 API에서도 확인합니다(규칙 8).
    assert [read.status_code, written.status_code, candidates.status_code] == [401, 401, 401]


async def test_nothing_is_yielded_to_until_a_program_is_listed(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == _DEFAULTS


async def test_method_and_programs_are_saved_where_the_scheduler_reads_them(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    method = await client.put(_PATH, json={"method": "unload"})
    programs = await client.put(_PATH, json={"programs": ["game.exe", "Editor.exe"]})

    assert method.status_code == 200
    assert method.json()["method"] == "unload"
    # 적지 않은 항목은 앞서의 값을 둡니다.
    assert programs.json() == {
        **_DEFAULTS,
        "method": "unload",
        "programs": ["game.exe", "Editor.exe"],
    }
    assert (await client.get(_PATH)).json() == programs.json()
    assert await _stored(create_session_factory(db_engine)) == YieldPolicy(
        method=YieldMethod.UNLOAD, programs=("game.exe", "Editor.exe")
    )


async def test_program_names_are_tidied_before_saving(client: httpx.AsyncClient) -> None:
    typed = ["  game.exe ", '"C:\\Program Files\\Studio\\Editor.exe"', "GAME", "editor.EXE"]

    response = await client.put(_PATH, json={"programs": typed})

    # 경로는 끝의 이름만 남기고, 같은 프로그램은 먼저 적은 것만 둡니다.
    assert response.json()["programs"] == ["game.exe", "Editor.exe"]


async def test_emptying_the_list_stops_yielding(client: httpx.AsyncClient) -> None:
    await client.put(_PATH, json={"programs": ["game.exe"]})

    response = await client.put(_PATH, json={"programs": []})

    assert response.json()["programs"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"programs": ["what?.exe"]},
        {"programs": ["game.exe", ".exe"]},
        {"programs": ["C:\\Games\\"]},
    ],
)
async def test_text_that_is_not_a_program_name_changes_nothing(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    await client.put(_PATH, json={"programs": ["editor.exe"]})

    response = await client.put(_PATH, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "yield_invalid_setting"
    assert (await client.get(_PATH)).json()["programs"] == ["editor.exe"]


@pytest.mark.parametrize(
    "body",
    [
        {"method": "sideways"},
        {"programs": "game.exe"},
        {"programs": [""]},
        {"programs": [f"program{index}.exe" for index in range(MAX_YIELD_PROGRAMS + 1)]},
        {"mode": "yield"},
    ],
)
async def test_malformed_requests_are_refused(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422
    assert (await client.get(_PATH)).json() == _DEFAULTS


async def test_candidates_are_empty_without_a_host_agent(client: httpx.AsyncClient) -> None:
    response = await client.get(f"{_PATH}/candidates")

    # 호스트 에이전트가 없으면 이름을 직접 적습니다.
    assert response.status_code == 200
    assert response.json() == {"programs": []}


class _Kit:
    """서비스와, 명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""

    def __init__(self, db_engine: AsyncEngine) -> None:
        self.session_factory = create_session_factory(db_engine)
        self.host = HostConnectionService(heartbeat_seconds=30)
        self.service = YieldSettingsService(
            session_factory=self.session_factory, control=HostControlService(host=self.host)
        )
        self.agent = FakeAgentLink()

    async def connect(self) -> asyncio.Task[None]:
        serving = asyncio.create_task(self.host.serve(self.agent))
        await self.agent.hello(capabilities=(CAPABILITY_CONTROL,))
        return serving

    async def disconnect(self, serving: asyncio.Task[None]) -> None:
        self.agent.disconnect()
        await serving


def _usage(name: str, memory_gb: int) -> ProcessUsage:
    return ProcessUsage(name=name, pid=100, cpu_percent=1.0, memory_bytes=memory_gb * _GB)


async def test_candidates_are_the_running_programs_not_yet_listed(db_engine: AsyncEngine) -> None:
    kit = _Kit(db_engine)
    async with session_scope(kit.session_factory) as session:
        policy = YieldPolicy(programs=("Editor",))
        await SettingsRepository(session).set(YIELD_POLICY_SETTING_KEY, policy.to_setting())
    serving = await kit.connect()
    try:
        asking = asyncio.create_task(kit.service.list_candidates())
        request = await kit.agent.receive()
        status = SystemStatusData(
            cpu_percent=10.0,
            cpu_count=8,
            memory_total_bytes=64 * _GB,
            memory_used_bytes=20 * _GB,
            top_by_memory=[
                _usage("game.exe", 9),
                _usage("editor.exe", 4),
                _usage("chrome.exe", 3),
                _usage("what?", 1),
            ],
        )
        await kit.agent.send(
            KIND_CONTROL_RESULT,
            ControlResult(ok=True, data=status.model_dump(mode="json")),
            reply_to=request.id,
        )
        candidates = await asking
    finally:
        await kit.disconnect(serving)

    assert request.kind == KIND_CONTROL_REQUEST
    assert request.payload["command"] == COMMAND_SYSTEM_STATUS
    # 메모리를 많이 쓰는 순서대로, 이미 목록에 있는 것(editor)과 이름으로 못 쓰는 것은 빼고 알려 줍니다.
    assert candidates.programs == ("game.exe", "chrome.exe")


async def test_candidates_are_empty_when_the_host_agent_cannot_answer(
    db_engine: AsyncEngine,
) -> None:
    kit = _Kit(db_engine)
    serving = await kit.connect()
    try:
        asking = asyncio.create_task(kit.service.list_candidates())
        request = await kit.agent.receive()
        failed = ControlResult(
            ok=False, error_code=ControlErrorCode.FAILED, error_detail="읽지 못함"
        )
        await kit.agent.send(KIND_CONTROL_RESULT, failed, reply_to=request.id)
        candidates = await asking
    finally:
        await kit.disconnect(serving)

    assert candidates.programs == ()
