"""
@file test_window_positions.py
@description 떠 있는 창과 판마다 따로 띄운 창을 옮긴 자리를 기억하고 처음 자리로 되돌리는 API의 테스트입니다(UI-17, UX-02).
@module backend.tests.test_window_positions
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.services.window_position_service import (
    WINDOW_PLACES_KEY,
    WINDOW_POSITIONS_KEY,
    WINDOW_SHAPES_KEY,
)
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import (
    FLOATING_WINDOW_NAMES,
    PANEL_WINDOW_IDS,
    PLACED_WINDOW_NAMES,
    SHAPED_WINDOW_NAMES,
    SIDE_PANEL_WINDOW_IDS,
    FeatureWindow,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/window-positions"
_PLACES = "/settings/window-positions/places"
_SHAPES = "/settings/window-positions/shapes"


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        await settings.delete(WINDOW_POSITIONS_KEY)
        await settings.delete(WINDOW_PLACES_KEY)
        await settings.delete(WINDOW_SHAPES_KEY)


@pytest.fixture(autouse=True)
async def _no_remembered_positions(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트마다 옮긴 창이 없는 상태에서 시작하고, 끝나면 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http:
        yield http


def test_every_feature_window_and_the_menu_can_be_remembered() -> None:
    assert {window.value for window in FeatureWindow} | {"menu"} == FLOATING_WINDOW_NAMES


async def test_nothing_is_remembered_at_first(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == {"positions": {}}


async def test_each_window_keeps_its_own_place(client: httpx.AsyncClient) -> None:
    await client.put(f"{_PATH}/settings", json={"x": 120, "y": 64})
    moved = await client.put(f"{_PATH}/menu", json={"x": 0, "y": 300})
    again = await client.put(f"{_PATH}/settings", json={"x": 480, "y": 16})

    assert moved.json() == {
        "positions": {"settings": {"x": 120, "y": 64}, "menu": {"x": 0, "y": 300}}
    }
    # 같은 창을 다시 옮기면 그 창의 자리만 바뀝니다.
    expected = {"settings": {"x": 480, "y": 16}, "menu": {"x": 0, "y": 300}}
    assert again.json() == {"positions": expected}
    assert (await client.get(_PATH)).json() == {"positions": expected}


async def test_places_survive_a_restart(client: httpx.AsyncClient, db_engine: AsyncEngine) -> None:
    await client.put(f"{_PATH}/training_data", json={"x": 40, "y": 80})

    # 백엔드를 새로 띄워도 DB에 적어 둔 자리를 읽습니다.
    restarted = create_app(build_test_settings(), engine=db_engine)
    transport = httpx.ASGITransport(app=restarted)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http:
        response = await http.get(_PATH)

    assert response.json() == {"positions": {"training_data": {"x": 40, "y": 80}}}


async def test_reset_forgets_every_place(client: httpx.AsyncClient) -> None:
    await client.put(f"{_PATH}/models", json={"x": 10, "y": 20})
    await client.put(f"{_PATH}/menu", json={"x": 30, "y": 40})

    reset = await client.delete(_PATH)

    assert reset.status_code == 200
    assert reset.json() == {"positions": {}}
    assert (await client.get(_PATH)).json() == {"positions": {}}
    # 지울 것이 없어도 실패하지 않습니다.
    assert (await client.delete(_PATH)).status_code == 200


async def test_an_unknown_window_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.put(f"{_PATH}/calculator", json={"x": 1, "y": 2})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_window"
    assert (await client.get(_PATH)).json() == {"positions": {}}


@pytest.mark.parametrize(
    "body",
    [
        {"x": -1, "y": 0},
        {"x": 0, "y": 20_001},
        {"x": 1.5, "y": 0},
        {"x": "12", "y": 0},
        {"x": True, "y": 0},
        {"x": 1},
        {"x": 1, "y": 2, "z": 3},
    ],
)
async def test_a_place_of_the_wrong_shape_is_refused(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(f"{_PATH}/menu", json=body)

    assert response.status_code == 422
    assert (await client.get(_PATH)).json() == {"positions": {}}


async def test_broken_stored_places_are_ignored(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    stored = {
        "menu": {"x": 5, "y": 6},
        "calculator": {"x": 1, "y": 2},
        "models": {"x": "left", "y": 2},
        "tools": "top",
    }
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(WINDOW_POSITIONS_KEY, stored)

    assert (await client.get(_PATH)).json() == {"positions": {"menu": {"x": 5, "y": 6}}}

    # 고쳐 적을 때 읽지 못한 것은 버립니다.
    moved = await client.put(f"{_PATH}/tools", json={"x": 7, "y": 8})
    assert moved.json() == {"positions": {"menu": {"x": 5, "y": 6}, "tools": {"x": 7, "y": 8}}}


async def test_window_positions_need_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as http:
        assert (await http.get(_PATH)).status_code == 401
        assert (await http.put(f"{_PATH}/menu", json={"x": 1, "y": 2})).status_code == 401
        assert (await http.delete(_PATH)).status_code == 401
        assert (await http.get(_PLACES)).status_code == 401
        assert (await http.put(f"{_PLACES}/chat", json={"x": 1, "y": 2})).status_code == 401


# ── 판마다 따로 띄운 창의 자리(UX-02) ───────────────────────


def test_every_panel_but_the_shared_one_can_be_placed() -> None:
    # float 창은 그 안에 보이는 메뉴나 기능 창의 이름으로 기억합니다. 보조 모니터의 판도 자리를 기억합니다.
    expected = (
        FLOATING_WINDOW_NAMES | (set(PANEL_WINDOW_IDS) - {"float"}) | set(SIDE_PANEL_WINDOW_IDS)
    )
    assert expected == PLACED_WINDOW_NAMES


async def test_a_window_on_a_monitor_to_the_left_keeps_its_negative_place(
    client: httpx.AsyncClient,
) -> None:
    await client.put(f"{_PLACES}/chat", json={"x": -900, "y": 40})
    moved = await client.put(f"{_PLACES}/settings", json={"x": 2400, "y": -300})

    expected = {"chat": {"x": -900, "y": 40}, "settings": {"x": 2400, "y": -300}}
    assert moved.status_code == 200
    assert moved.json() == {"places": expected}
    assert (await client.get(_PLACES)).json() == {"places": expected}


async def test_places_and_positions_are_kept_apart(client: httpx.AsyncClient) -> None:
    await client.put(f"{_PATH}/menu", json={"x": 10, "y": 20})
    await client.put(f"{_PLACES}/menu", json={"x": -500, "y": 700})

    # 한 화면 안의 자리(CSS 화소)와 모든 모니터를 잇는 좌표는 서로 건드리지 않습니다.
    assert (await client.get(_PATH)).json() == {"positions": {"menu": {"x": 10, "y": 20}}}
    assert (await client.get(_PLACES)).json() == {"places": {"menu": {"x": -500, "y": 700}}}


async def test_reset_forgets_the_places_of_separate_windows_too(client: httpx.AsyncClient) -> None:
    await client.put(f"{_PATH}/menu", json={"x": 10, "y": 20})
    await client.put(f"{_PLACES}/system", json={"x": 30, "y": 40})

    await client.delete(_PATH)

    assert (await client.get(_PATH)).json() == {"positions": {}}
    assert (await client.get(_PLACES)).json() == {"places": {}}


@pytest.mark.parametrize("window", ["float", "calculator"])
async def test_an_unknown_separate_window_is_refused(
    client: httpx.AsyncClient, window: str
) -> None:
    response = await client.put(f"{_PLACES}/{window}", json={"x": 1, "y": 2})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_window"


@pytest.mark.parametrize(
    "body",
    [
        {"x": -20_001, "y": 0},
        {"x": 0, "y": 20_001},
        {"x": 1.5, "y": 0},
        {"x": True, "y": 0},
        {"x": 1},
    ],
)
async def test_a_separate_place_of_the_wrong_shape_is_refused(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(f"{_PLACES}/chat", json=body)

    assert response.status_code == 422
    assert (await client.get(_PLACES)).json() == {"places": {}}


async def test_broken_stored_separate_places_are_ignored(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    stored = {"chat": {"x": -5, "y": 6}, "float": {"x": 1, "y": 2}, "system": "top"}
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(WINDOW_PLACES_KEY, stored)

    assert (await client.get(_PLACES)).json() == {"places": {"chat": {"x": -5, "y": 6}}}


def test_panels_with_a_title_bar_and_floating_windows_can_be_shaped() -> None:
    assert {"system", "recent", "chat", "menu", "settings"} <= SHAPED_WINDOW_NAMES
    # 보조 모니터의 작업 판과 활동 기록 판도 주 모니터의 판처럼 접고 크기를 바꿉니다.
    assert set(SIDE_PANEL_WINDOW_IDS) <= SHAPED_WINDOW_NAMES
    # 단추 줄, 알림 판, 첫 설정 화면은 내용만큼만 차지합니다.
    assert SHAPED_WINDOW_NAMES.isdisjoint({"dock", "notices", "setup", "float"})


async def test_each_window_keeps_its_own_shape(client: httpx.AsyncClient) -> None:
    assert (await client.get(_SHAPES)).json() == {"shapes": {}}

    folded = await client.put(f"{_SHAPES}/system", json={"is_folded": True})
    sized = await client.put(f"{_SHAPES}/chat", json={"width": 520, "height": 640})

    assert folded.status_code == 200
    assert sized.json() == {
        "shapes": {
            "system": {"is_folded": True, "is_expanded": False, "width": None, "height": None},
            "chat": {"is_folded": False, "is_expanded": False, "width": 520, "height": 640},
        }
    }
    assert (await client.get(_SHAPES)).json() == sized.json()


async def test_going_back_to_the_first_shape_forgets_it(client: httpx.AsyncClient) -> None:
    await client.put(f"{_SHAPES}/recent", json={"is_folded": True})

    unfolded = await client.put(f"{_SHAPES}/recent", json={"is_folded": False})

    assert unfolded.json() == {"shapes": {}}


async def test_reset_forgets_the_shapes_too(client: httpx.AsyncClient) -> None:
    await client.put(f"{_SHAPES}/chat", json={"width": 520, "height": 640})
    await client.put(f"{_PLACES}/chat", json={"x": 30, "y": 40})

    await client.delete(_PATH)

    assert (await client.get(_SHAPES)).json() == {"shapes": {}}
    assert (await client.get(_PLACES)).json() == {"places": {}}


@pytest.mark.parametrize("window", ["dock", "notices", "float", "calculator"])
async def test_a_window_that_has_no_shape_is_refused(
    client: httpx.AsyncClient, window: str
) -> None:
    response = await client.put(f"{_SHAPES}/{window}", json={"is_folded": True})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_window"


@pytest.mark.parametrize(
    "body",
    [
        {"width": 119},
        {"height": 8_001},
        {"width": 300.5},
        {"width": True},
        {"is_folded": "yes"},
        {"is_folded": True, "depth": 3},
    ],
)
async def test_a_shape_of_the_wrong_form_is_refused(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(f"{_SHAPES}/chat", json=body)

    assert response.status_code == 422
    assert (await client.get(_SHAPES)).json() == {"shapes": {}}


async def test_broken_stored_shapes_are_ignored(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    stored = {
        "chat": {"is_folded": True, "width": None, "height": None},
        "dock": {"is_folded": True},
        "system": {"width": 5},
        "recent": "small",
    }
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(WINDOW_SHAPES_KEY, stored)

    assert (await client.get(_SHAPES)).json() == {
        "shapes": {"chat": {"is_folded": True, "is_expanded": False, "width": None, "height": None}}
    }


async def test_window_shapes_need_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get(_SHAPES)).status_code == 401
        assert (await anonymous.put(f"{_SHAPES}/chat", json={"is_folded": True})).status_code == 401
