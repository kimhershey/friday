"""
@file test_quiet_hours.py
@description 조용한 시간 설정 API와, 지금이 조용한 시간인지 가리는 계산을 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_quiet_hours
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.quiet_hours import QuietHoursBody, QuietRings
from backend.app.services.quiet_hours_service import QuietHoursService, is_between
from backend.tests.conftest import AGENT_TOKEN, WEB_TOKEN, build_test_settings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.settings import SettingRow
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/quiet-hours"
_DEFAULTS = {
    "is_enabled": False,
    "start": "23:00:00",
    "end": "07:00:00",
    "rings": "alarms",
    "is_quiet_now": False,
}


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(SettingRow).where(SettingRow.key.like("quiet_hours.%")))


@pytest.fixture(autouse=True)
async def clean_quiet_hours(db_engine: AsyncEngine) -> AsyncIterator[None]:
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


class _Clock:
    """서울의 시각으로 맞추는 시계."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)

    def set_seoul(self, hour: int, minute: int = 0) -> None:
        self.now = datetime(2026, 12, 3, hour, minute, tzinfo=ZoneInfo("Asia/Seoul")).astimezone(
            UTC
        )

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def service(db_engine: AsyncEngine, clock: _Clock) -> QuietHoursService:
    return QuietHoursService(
        session_factory=create_session_factory(db_engine), timezone="Asia/Seoul", now=clock
    )


# ── 시각의 계산 ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (time(22, 59), False),
        (time(23, 0), True),
        (time(3, 30), True),
        (time(6, 59), True),
        (time(7, 0), False),
        (time(12, 0), False),
    ],
)
def test_a_time_that_crosses_midnight_is_told_apart(moment: time, expected: bool) -> None:
    assert is_between(moment, time(23, 0), time(7, 0)) is expected


def test_a_time_within_one_day_and_an_empty_time() -> None:
    assert is_between(time(13, 0), time(12, 0), time(14, 0)) is True
    assert is_between(time(14, 0), time(12, 0), time(14, 0)) is False
    # 시작과 끝이 같으면 빈 시간입니다.
    assert is_between(time(9, 0), time(9, 0), time(9, 0)) is False


# ── 지금 알려도 되는지 ─────────────────────────────────────────


async def test_nothing_is_held_back_until_quiet_hours_are_turned_on(
    service: QuietHoursService, clock: _Clock
) -> None:
    clock.set_seoul(2)

    assert (service.is_quiet, service.speaks_reminders, service.speaks_reports) == (
        False,
        True,
        True,
    )

    await service.update_settings(QuietHoursBody(is_enabled=True))
    assert (service.is_quiet, service.speaks_reminders, service.speaks_reports) == (
        True,
        False,
        False,
    )

    # 낮에는 다시 말합니다.
    clock.set_seoul(14)
    assert (service.is_quiet, service.speaks_reminders, service.speaks_reports) == (
        False,
        True,
        True,
    )


async def test_reminders_may_be_spoken_in_quiet_hours_when_chosen(
    service: QuietHoursService, clock: _Clock
) -> None:
    clock.set_seoul(23, 30)
    body = QuietHoursBody(is_enabled=True, rings=QuietRings.ALARMS_AND_REMINDERS)

    await service.update_settings(body)

    # 알림은 말하지만, 놓친 예약의 보고와 명령 예약의 결과는 여전히 말하지 않습니다.
    assert (service.is_quiet, service.speaks_reminders, service.speaks_reports) == (
        True,
        True,
        False,
    )


# ── API ───────────────────────────────────────────────


async def test_quiet_hours_start_turned_off(client: httpx.AsyncClient) -> None:
    response = await client.get(_PATH)

    assert response.status_code == 200
    assert response.json() == _DEFAULTS


async def test_only_the_given_values_are_changed_and_they_survive_a_restart(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    first = await client.put(_PATH, json={"is_enabled": True, "start": "22:30"})
    second = await client.put(_PATH, json={"rings": "alarms_and_reminders", "end": "06:15:40"})

    assert first.status_code == 200
    changed = {key: first.json()[key] for key in ("is_enabled", "start", "end", "rings")}
    assert changed == {
        "is_enabled": True,
        "start": "22:30:00",
        "end": "07:00:00",
        "rings": "alarms",
    }
    # 초는 떼고 분까지만 둡니다.
    assert (second.json()["end"], second.json()["rings"]) == ("06:15:00", "alarms_and_reminders")

    # 백엔드를 새로 띄워도 그대로 있습니다. 뜰 때 읽어 듭니다.
    restarted = create_app(build_test_settings(), engine=db_engine)
    service: QuietHoursService = restarted.state.quiet_hours_service
    assert await service.load() is True
    kept = service.view()
    assert (kept.is_enabled, kept.start, kept.end) == (True, time(22, 30), time(6, 15))
    assert kept.rings is QuietRings.ALARMS_AND_REMINDERS


async def test_values_of_the_wrong_shape_are_refused(client: httpx.AsyncClient) -> None:
    bodies = [
        {"start": "25:00"},
        {"rings": "everything"},
        {"is_enabled": "가끔"},
        {"start": "23:00+09:00"},
        {"volume": 3},
    ]

    for body in bodies:
        assert (await client.put(_PATH, json=body)).status_code == 422
    assert (await client.get(_PATH)).json() == _DEFAULTS


async def test_stored_values_of_the_wrong_shape_fall_back(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        repository = SettingsRepository(session)
        await repository.set("quiet_hours.start", "밤")
        await repository.set("quiet_hours.rings", 7)
        await repository.set("quiet_hours.is_enabled", "yes")

    assert (await client.get(_PATH)).json() == _DEFAULTS


async def test_it_runs_without_the_database() -> None:
    unreachable = create_app(build_test_settings())
    service: QuietHoursService = unreachable.state.quiet_hours_service

    assert await service.load() is False
    assert service.view().is_enabled is False


async def test_the_web_service_token_is_required(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        no_token = await anonymous.get(_PATH)
        as_agent = await anonymous.put(
            _PATH,
            json={"is_enabled": True},
            headers={"Authorization": build_authorization_value(AGENT_TOKEN)},
        )

    assert (no_token.status_code, as_agent.status_code) == (401, 401)
