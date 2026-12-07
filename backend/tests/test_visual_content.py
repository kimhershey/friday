"""
@file test_visual_content.py
@description 눈으로 봐야 할 내용이 생겼을 때 할 일(UI-12)을 고르는 API와, 고른 대로 화면을 여는지를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_visual_content

테스트가 호스트 에이전트 노릇을 합니다. 실제 창은 띄우지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.services.display_service import VISUAL_CONTENT_KEY, DisplayService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.status_stream_service import StatusStreamService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import ScreenMode, VisualContentAction
from shared.protocol.host_link import (
    CAPABILITY_DISPLAY,
    KIND_DISPLAY_MODE,
    KIND_DISPLAY_SET_MODE,
    DisplayMode,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/display/visual-content"


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).delete(VISUAL_CONTENT_KEY)


@pytest.fixture(autouse=True)
async def clean_visual_content(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 고른 적이 없는 상태에서 시작하고, 끝나면 지웁니다."""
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


@pytest.fixture
async def agent(app: FastAPI) -> AsyncIterator[FakeAgentLink]:
    """표시 창을 다룬다고 알린 시험용 호스트 에이전트."""
    host: HostConnectionService = app.state.host_connection_service
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_DISPLAY,))
    # 붙으면 지금의 화면 모드를 한 번 알려 옵니다.
    await link.expect(KIND_DISPLAY_SET_MODE)
    yield link
    link.disconnect()
    await serving


def _service(db_engine: AsyncEngine) -> DisplayService:
    """DB에 붙은 화면 표시 서비스를 새로 만듭니다. 백엔드를 다시 띄운 것과 같습니다."""
    return DisplayService(
        host=HostConnectionService(heartbeat_seconds=30.0),
        stream=StatusStreamService(),
        initial_mode=ScreenMode.MINIMIZED,
        session_factory=create_session_factory(db_engine),
    )


def _mode(service: DisplayService) -> ScreenMode:
    """지금의 화면 모드. 함수로 읽어, 타입 검사기가 앞선 확인의 값으로 좁혀 보지 않게 합니다."""
    return service.status.mode


# ── 고르기 ───────────────────────────────────────────────


async def test_the_default_is_to_open_the_screen(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == {"action": "maximize"}


async def test_a_change_is_saved(client: httpx.AsyncClient, db_engine: AsyncEngine) -> None:
    response = await client.put(_PATH, json={"action": "announce"})

    assert response.status_code == 200
    assert response.json() == {"action": "announce"}
    assert (await client.get(_PATH)).json() == {"action": "announce"}
    async with session_scope(create_session_factory(db_engine)) as session:
        assert await SettingsRepository(session).get(VISUAL_CONTENT_KEY) == "announce"


async def test_the_saved_choice_survives_a_restart(db_engine: AsyncEngine) -> None:
    await _service(db_engine).set_visual_content(VisualContentAction.ANNOUNCE)

    again = _service(db_engine)
    await again.load()

    assert again.visual_content is VisualContentAction.ANNOUNCE


async def test_an_unknown_saved_value_falls_back_to_the_default(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(VISUAL_CONTENT_KEY, "shout")

    service = _service(db_engine)
    await service.load()

    assert service.visual_content is VisualContentAction.MAXIMIZE


@pytest.mark.parametrize("body", [{"action": "shout"}, {"action": True}, {}, {"view": "maximize"}])
async def test_an_unknown_choice_is_rejected(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422


async def test_the_web_service_token_is_required(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        responses = [await bare.get(_PATH), await bare.put(_PATH, json={"action": "announce"})]

    assert [response.status_code for response in responses] == [401, 401]


# ── 화면 열기 ────────────────────────────────────────────


async def test_content_to_see_opens_the_minimized_screen(db_engine: AsyncEngine) -> None:
    service = _service(db_engine)

    assert await service.show_visual_content() is True
    assert _mode(service) is ScreenMode.MAXIMIZED
    # 이미 열려 있으면 다시 열지 않습니다.
    assert await service.show_visual_content() is False


async def test_the_mode_is_kept_when_being_told_is_chosen(db_engine: AsyncEngine) -> None:
    service = _service(db_engine)
    await service.set_visual_content(VisualContentAction.ANNOUNCE)

    assert await service.show_visual_content() is False
    assert _mode(service) is ScreenMode.MINIMIZED


async def test_the_host_agent_is_told_the_screen_opened_by_itself(
    app: FastAPI, agent: FakeAgentLink
) -> None:
    service: DisplayService = app.state.display_service
    await service.set_mode(ScreenMode.MINIMIZED)
    asked = await agent.expect(KIND_DISPLAY_SET_MODE)
    # 사용자가 바꾼 모드에는 스스로 바꿨다는 표시가 없습니다.
    assert asked["is_automatic"] is False

    await service.show_visual_content()
    opened = await agent.expect(KIND_DISPLAY_SET_MODE)

    assert opened["mode"] == "maximized"
    assert opened["is_automatic"] is True


async def test_the_screen_goes_back_when_the_host_agent_does_not_open_it(
    app: FastAPI, agent: FakeAgentLink
) -> None:
    service: DisplayService = app.state.display_service
    await service.set_mode(ScreenMode.MINIMIZED)
    await agent.expect(KIND_DISPLAY_SET_MODE)
    await service.show_visual_content()
    await agent.expect(KIND_DISPLAY_SET_MODE)

    # 전체 화면 프로그램이 앞에 있어 따르지 않은 호스트 에이전트가 지금의 모드를 다시 알립니다.
    await agent.send(KIND_DISPLAY_MODE, DisplayMode(mode=ScreenMode.MINIMIZED))
    await agent.sync()

    assert _mode(service) is ScreenMode.MINIMIZED
