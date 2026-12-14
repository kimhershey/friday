"""
@file test_ui_settings.py
@description 화면 설정(테마, 표시 언어, 움직임 줄이기, 막의 투명도) API를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_ui_settings
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.ui_settings import EVENT_UI_SETTINGS, UiSettingsView, VeilView
from backend.app.services.status_stream_service import StatusStreamService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.config.settings import Locale
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.settings import SettingRow
from shared.domain.ui import MotionChoice, ThemeChoice
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/ui"
# 고른 적이 없을 때의 막의 투명도(퍼센트).
_VEIL = {"minimized": 80, "maximized": 86}
# 판의 바탕 진하기를 고른 적이 없을 때의 응답 항목: 테마의 값을 따릅니다.
_NO_PANEL_OPACITY = {"panel_opacity": None}


async def _clear_ui_settings(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(SettingRow).where(SettingRow.key.like("ui.%")))


@pytest.fixture(autouse=True)
async def clean_ui_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    await _clear_ui_settings(db_engine)
    yield
    await _clear_ui_settings(db_engine)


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


async def test_defaults_are_the_dark_theme_and_the_configured_language(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == {
        "theme": "dark",
        "locale": "ko",
        "motion": "os",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }


async def test_only_the_given_items_change_and_they_are_kept(client: httpx.AsyncClient) -> None:
    changed = await client.put(_PATH, json={"theme": "light"})

    assert changed.status_code == 200
    assert changed.json() == {
        "theme": "light",
        "locale": "ko",
        "motion": "os",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }

    again = await client.put(_PATH, json={"locale": "en"})

    assert again.json() == {
        "theme": "light",
        "locale": "en",
        "motion": "os",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }
    assert (await client.get(_PATH)).json() == {
        "theme": "light",
        "locale": "en",
        "motion": "os",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }


async def test_a_change_reaches_open_screens_and_ones_that_open_later(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    stream: StatusStreamService = app.state.status_stream_service

    await client.put(_PATH, json={"theme": "os"})

    # 나중에 붙는 화면도 처음에 지금 값을 받습니다.
    subscription = stream.subscribe(heartbeat_seconds=5.0)
    received = {}
    async for event in subscription:
        if event is None:
            break
        received[event.name] = event.payload
        if event.name == EVENT_UI_SETTINGS:
            break
    await subscription.aclose()

    assert received[EVENT_UI_SETTINGS] == UiSettingsView(
        theme=ThemeChoice.OS,
        locale=Locale.KO,
        motion=MotionChoice.OS,
        veil=VeilView(minimized=80, maximized=86),
        panel_opacity=None,
    )


async def test_nothing_is_announced_before_the_first_change(app: FastAPI) -> None:
    stream: StatusStreamService = app.state.status_stream_service
    announced: list[str] = []
    original_publish = stream.publish

    def record(name: str, payload: object, *, keep: bool) -> None:
        announced.append(name)
        original_publish(name, payload, keep=keep)  # type: ignore[arg-type]

    stream.publish = record  # type: ignore[method-assign]

    await app.state.ui_settings_service.get_settings()

    assert EVENT_UI_SETTINGS not in announced


@pytest.mark.parametrize(
    "body",
    [
        {"theme": "purple"},
        {"locale": "jp"},
        {"theme": "light", "accent": "red"},
        {"theme": 3},
        {"motion": "slow"},
        {"veil": {"minimized": 49}},
        {"veil": {"maximized": 101}},
        {"veil": {"minimized": "80"}},
        {"veil": {"minimized": 80.5}},
        {"veil": {"minimized": True}},
        {"veil": {"side": 80}},
        {"veil": 80},
        {"panel_opacity": 39},
        {"panel_opacity": 101},
        {"panel_opacity": "80"},
        {"panel_opacity": 80.5},
        {"panel_opacity": True},
    ],
)
async def test_unknown_values_and_items_are_rejected(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422
    assert (await client.get(_PATH)).json() == {
        "theme": "dark",
        "locale": "ko",
        "motion": "os",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }


async def test_a_stored_value_that_is_no_longer_known_falls_back_to_the_default(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        repository = SettingsRepository(session)
        await repository.set("ui.theme", "sepia")
        await repository.set("ui.locale", 7)

    assert (await client.get(_PATH)).json() == {
        "theme": "dark",
        "locale": "ko",
        "motion": "os",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }


async def test_the_web_service_token_is_required(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get(_PATH)).status_code == 401
        assert (await anonymous.put(_PATH, json={"theme": "light"})).status_code == 401


async def test_motion_can_be_reduced_or_kept_whatever_the_system_says(
    client: httpx.AsyncClient,
) -> None:
    reduced = await client.put(_PATH, json={"motion": "reduced"})

    assert reduced.json() == {
        "theme": "dark",
        "locale": "ko",
        "motion": "reduced",
        "veil": _VEIL,
        **_NO_PANEL_OPACITY,
    }

    full = await client.put(_PATH, json={"motion": "full"})

    assert full.json()["motion"] == "full"
    assert (await client.get(_PATH)).json()["motion"] == "full"


async def test_the_veil_of_each_mode_changes_on_its_own_and_is_kept(
    client: httpx.AsyncClient,
) -> None:
    changed = await client.put(_PATH, json={"veil": {"minimized": 65}})

    assert changed.status_code == 200
    assert changed.json()["veil"] == {"minimized": 65, "maximized": 86}

    again = await client.put(_PATH, json={"veil": {"maximized": 100}})

    assert again.json()["veil"] == {"minimized": 65, "maximized": 100}
    assert (await client.get(_PATH)).json() == {
        "theme": "dark",
        "locale": "ko",
        "motion": "os",
        "veil": {"minimized": 65, "maximized": 100},
        **_NO_PANEL_OPACITY,
    }


async def test_the_veil_takes_both_ends_of_the_range(client: httpx.AsyncClient) -> None:
    response = await client.put(_PATH, json={"veil": {"minimized": 50, "maximized": 100}})

    assert response.json()["veil"] == {"minimized": 50, "maximized": 100}


async def test_a_changed_veil_reaches_open_screens(app: FastAPI, client: httpx.AsyncClient) -> None:
    stream: StatusStreamService = app.state.status_stream_service

    await client.put(_PATH, json={"veil": {"minimized": 70}})

    subscription = stream.subscribe(heartbeat_seconds=5.0)
    received = {}
    async for event in subscription:
        if event is None:
            break
        received[event.name] = event.payload
        if event.name == EVENT_UI_SETTINGS:
            break
    await subscription.aclose()

    announced = received[EVENT_UI_SETTINGS]
    assert isinstance(announced, UiSettingsView)
    assert announced.veil == VeilView(minimized=70, maximized=86)


async def test_a_stored_veil_out_of_range_falls_back_to_the_default(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        repository = SettingsRepository(session)
        await repository.set("ui.veil_minimized", 20)
        await repository.set("ui.veil_maximized", "clear")

    assert (await client.get(_PATH)).json()["veil"] == _VEIL


async def test_the_panel_opacity_follows_the_theme_until_it_is_chosen(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    assert (await client.get(_PATH)).json()["panel_opacity"] is None

    changed = await client.put(_PATH, json={"panel_opacity": 40})

    assert changed.status_code == 200
    assert changed.json()["panel_opacity"] == 40
    # 다른 항목을 바꿔도 그대로 남고, 다른 항목도 건드리지 않습니다.
    after = await client.put(_PATH, json={"theme": "light"})
    assert after.json()["panel_opacity"] == 40
    assert after.json()["veil"] == _VEIL
    assert (await client.put(_PATH, json={"panel_opacity": 100})).json()["panel_opacity"] == 100

    # 저장된 값이 범위 밖이면 고른 적이 없는 것으로 봅니다.
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set("ui.panel_opacity", 5)
    assert (await client.get(_PATH)).json()["panel_opacity"] is None
