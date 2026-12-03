"""
@file test_permission_settings.py
@description 권한 설정(승인의 대답을 기다리는 시간, 열어도 되는 내부 주소) API를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_permission_settings
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.web_browser import WebBlockedError
from backend.app.schemas.permission_settings import PermissionSettingsBody
from backend.app.services.approval_service import ApprovalService
from backend.app.services.permission_settings_service import PermissionSettingsService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.web_address_guard import WebAddressGuard
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.settings import SettingRow
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/permissions"
_DEFAULTS = {
    "approval_wait_seconds": 90,
    "approval_wait_choices": [60, 90, 120],
    "fixed_internal_hosts": [],
    "internal_hosts": [],
}


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(SettingRow).where(SettingRow.key.like("permissions.%")))


@pytest.fixture(autouse=True)
async def clean_permission_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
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


class _Kit:
    """서비스와, 그것이 값을 입히는 승인 서비스와 주소 문지기."""

    def __init__(self, db_engine: AsyncEngine, *, fixed: tuple[str, ...] = ()) -> None:
        session_factory = create_session_factory(db_engine)
        self.approvals = ApprovalService(
            session_factory=session_factory, stream=StatusStreamService(), wait_seconds=90.0
        )
        self.guard = WebAddressGuard(allowed_internal_hosts=fixed)
        self.service = PermissionSettingsService(
            session_factory=session_factory,
            approvals=self.approvals,
            guard=self.guard,
            default_wait_seconds=90.0,
        )


async def _store(db_engine: AsyncEngine, key: str, value: object) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(key, value)


# ── API ─────────────────────────────────────────────────


async def test_defaults_come_from_the_environment(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == _DEFAULTS


async def test_only_the_given_items_change_and_they_are_kept(client: httpx.AsyncClient) -> None:
    changed = await client.put(_PATH, json={"approval_wait_seconds": 120})

    assert changed.status_code == 200
    assert changed.json() == {**_DEFAULTS, "approval_wait_seconds": 120}

    again = await client.put(_PATH, json={"internal_hosts": ["router.home"]})

    expected = {**_DEFAULTS, "approval_wait_seconds": 120, "internal_hosts": ["router.home"]}
    assert again.json() == expected
    assert (await client.get(_PATH)).json() == expected


async def test_hosts_are_tidied_and_repeats_are_dropped(client: httpx.AsyncClient) -> None:
    response = await client.put(
        _PATH, json={"internal_hosts": [" NAS.Local ", "192.168.0.20", "nas.local"]}
    )

    assert response.json()["internal_hosts"] == ["nas.local", "192.168.0.20"]


async def test_every_host_can_be_taken_out(client: httpx.AsyncClient) -> None:
    await client.put(_PATH, json={"internal_hosts": ["router.home"]})

    response = await client.put(_PATH, json={"internal_hosts": []})

    assert response.json()["internal_hosts"] == []


@pytest.mark.parametrize(
    "body",
    [
        {"approval_wait_seconds": 45},
        {"approval_wait_seconds": 100000},
        {"internal_hosts": ["http://router.home"]},
        {"internal_hosts": ["router.home:8080"]},
        {"internal_hosts": ["router.home", "192.168.0.0/24"]},
        {"approval_wait_seconds": 60, "internal_hosts": ["bad host"]},
    ],
)
async def test_a_wrong_value_changes_nothing(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "permission_invalid_setting"
    assert (await client.get(_PATH)).json() == _DEFAULTS


@pytest.mark.parametrize(
    "body",
    [
        {"approval_wait_seconds": "long"},
        {"internal_hosts": "router.home"},
        {"internal_hosts": [""]},
        {"internal_hosts": [f"host{index}.home" for index in range(21)]},
        {"grade_four_list": []},
        {"ask_before_running": False},
    ],
)
async def test_unknown_items_and_shapes_are_rejected(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422
    assert (await client.get(_PATH)).json() == _DEFAULTS


async def test_the_web_service_token_is_required(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get(_PATH)).status_code == 401
        changed = await anonymous.put(_PATH, json={"internal_hosts": ["127.0.0.1"]})
        assert changed.status_code == 401


# ── 입히기 ────────────────────────────────────────────────


async def test_a_change_reaches_the_approval_service_and_the_guard_at_once(
    db_engine: AsyncEngine,
) -> None:
    kit = _Kit(db_engine)
    with pytest.raises(WebBlockedError):
        await kit.guard.check("http://192.168.0.20/")

    await kit.service.update_settings(
        PermissionSettingsBody(approval_wait_seconds=60, internal_hosts=("192.168.0.20",))
    )

    assert kit.approvals.wait_seconds == 60.0
    await kit.guard.check("http://192.168.0.20/")

    await kit.service.update_settings(PermissionSettingsBody(internal_hosts=()))

    with pytest.raises(WebBlockedError):
        await kit.guard.check("http://192.168.0.20/")
    assert kit.approvals.wait_seconds == 60.0


async def test_stored_settings_are_applied_when_the_backend_starts(
    db_engine: AsyncEngine,
) -> None:
    await _store(db_engine, "permissions.approval_wait_seconds", 120)
    await _store(db_engine, "permissions.internal_hosts", ["192.168.0.20"])
    kit = _Kit(db_engine)
    assert kit.approvals.wait_seconds == 90.0

    view = await kit.service.load()

    assert view is not None
    assert view.approval_wait_seconds == 120
    assert kit.approvals.wait_seconds == 120.0
    await kit.guard.check("http://192.168.0.20/")


async def test_stored_values_that_are_no_longer_valid_fall_back(db_engine: AsyncEngine) -> None:
    await _store(db_engine, "permissions.approval_wait_seconds", 5)
    await _store(
        db_engine, "permissions.internal_hosts", ["http://bad", 7, "nas.local", "nas.local"]
    )
    kit = _Kit(db_engine)

    view = await kit.service.load()

    assert view is not None
    assert view.approval_wait_seconds == 90
    assert view.internal_hosts == ("nas.local",)
    assert kit.approvals.wait_seconds == 90.0


async def test_hosts_allowed_by_the_environment_are_shown_apart_and_cannot_be_taken_out(
    db_engine: AsyncEngine,
) -> None:
    kit = _Kit(db_engine, fixed=("Router.Home",))

    view = await kit.service.update_settings(
        PermissionSettingsBody(internal_hosts=("router.home", "nas.local"))
    )

    assert view.fixed_internal_hosts == ("router.home",)
    assert view.internal_hosts == ("nas.local",)

    emptied = await kit.service.update_settings(PermissionSettingsBody(internal_hosts=()))

    assert emptied.fixed_internal_hosts == ("router.home",)
    assert kit.guard.fixed_hosts == ("router.home",)


async def test_the_backend_still_starts_when_the_database_cannot_be_reached() -> None:
    # 닿지 않는 DB를 가리키는 설정으로 만든 앱의 서비스입니다.
    app = create_app(build_test_settings())
    service: PermissionSettingsService = app.state.permission_settings_service

    assert await service.load() is None
    assert app.state.approval_service.wait_seconds == 90.0
