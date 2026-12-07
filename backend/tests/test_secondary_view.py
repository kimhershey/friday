"""
@file test_secondary_view.py
@description 보조 모니터에 띄울 것(UI-11, UI-12)을 바꾸고 저장하는 API를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_secondary_view
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.voice_status import DisplayStatus
from backend.app.services.display_service import DisplayService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.status_stream_service import StatusStreamService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.settings import SettingRow
from shared.domain.display import ScreenMode, SecondaryView
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/display/secondary-view"
_KEY = "display.secondary_view"


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(SettingRow).where(SettingRow.key == _KEY))


@pytest.fixture(autouse=True)
async def clean_secondary_view(db_engine: AsyncEngine) -> AsyncIterator[None]:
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


def _service(db_engine: AsyncEngine, stream: StatusStreamService | None = None) -> DisplayService:
    """DB에 붙은 화면 표시 서비스를 새로 만듭니다. 백엔드를 다시 띄운 것과 같습니다."""
    return DisplayService(
        host=HostConnectionService(heartbeat_seconds=30.0),
        stream=stream if stream is not None else StatusStreamService(),
        initial_mode=ScreenMode.MAXIMIZED,
        session_factory=create_session_factory(db_engine),
    )


async def test_the_default_is_the_job_and_activity_panels(db_engine: AsyncEngine) -> None:
    service = _service(db_engine)

    assert await service.load() is True
    assert service.status.secondary_view is SecondaryView.PANELS
    assert service.host_message.secondary is SecondaryView.PANELS


async def test_a_change_is_saved_and_told_to_the_screens(
    client: httpx.AsyncClient, app: FastAPI, db_engine: AsyncEngine
) -> None:
    response = await client.put(_PATH, json={"view": "mark_only"})

    assert response.status_code == 200
    assert response.json() == {"mode": "maximized", "secondary_view": "mark_only"}
    # 화면 모드는 그대로이고, 나중에 붙는 화면도 바뀐 값을 받습니다.
    snapshot = await client.get("/voice-status")
    assert snapshot.json()["display"] == {"mode": "maximized", "secondary_view": "mark_only"}

    async with session_scope(create_session_factory(db_engine)) as session:
        assert await SettingsRepository(session).get(_KEY) == "mark_only"


async def test_the_saved_choice_survives_a_restart(db_engine: AsyncEngine) -> None:
    await _service(db_engine).set_secondary_view(SecondaryView.NONE)

    # 새로 띄운 서비스는 저장된 값을 읽어 들인 뒤에 그 값을 따릅니다.
    again = _service(db_engine)
    await again.load()

    assert again.status.secondary_view is SecondaryView.NONE
    assert again.host_message.secondary is SecondaryView.NONE


async def test_an_unknown_saved_value_falls_back_to_the_default(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(_KEY, "everything")

    service = _service(db_engine)
    await service.load()

    assert service.status.secondary_view is SecondaryView.PANELS


async def test_changing_the_mode_keeps_the_secondary_view(db_engine: AsyncEngine) -> None:
    service = _service(db_engine)
    await service.set_secondary_view(SecondaryView.MARK_ONLY)

    status = await service.set_mode(ScreenMode.MINIMIZED)

    assert status == DisplayStatus(
        mode=ScreenMode.MINIMIZED, secondary_view=SecondaryView.MARK_ONLY
    )


async def test_an_unknown_view_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.put(_PATH, json={"view": "everything"})

    assert response.status_code == 422


async def test_the_web_service_token_is_required(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        response = await bare.put(_PATH, json={"view": "none"})

    assert response.status_code == 401
