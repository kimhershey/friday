"""
@file test_health.py
@description 상태 점검 API와 서비스 토큰 확인을 검증합니다(NF-08).
@module backend.tests.test_health
"""

import dataclasses

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.tests.conftest import AGENT_TOKEN, build_test_settings
from shared.config.settings import BrowserSettings
from shared.protocol.service_token import build_authorization_value


def test_liveness_needs_no_token(client: TestClient) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_requires_service_token(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "service_token_invalid"


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer wrong-token",
        "Basic abc",
        # 다른 연결(IF-03)의 토큰으로는 IF-02의 API를 부를 수 없습니다.
        build_authorization_value(AGENT_TOKEN),
    ],
)
def test_readiness_rejects_wrong_token(client: TestClient, authorization: str) -> None:
    response = client.get("/health/ready", headers={"Authorization": authorization})

    assert response.status_code == 401


def test_readiness_reports_database_down(client: TestClient, web_headers: dict[str, str]) -> None:
    response = client.get("/health/ready", headers=web_headers)

    assert response.status_code == 200
    assert response.json() == {
        "status": "down",
        "database": "down",
        "host_agent": "down",
        "internet": "unknown",
    }


@pytest.mark.db
async def test_readiness_reports_database_ok(
    db_engine: AsyncEngine, web_headers: dict[str, str]
) -> None:
    app = create_app(build_test_settings(), engine=db_engine)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        response = await async_client.get("/health/ready", headers=web_headers)

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "host_agent": "down",
        "internet": "unknown",
    }


class _Probe:
    """정해 둔 답을 하는 시험용 탐침."""

    def __init__(self, *, is_online: bool) -> None:
        self._is_online = is_online

    async def is_reachable(self) -> bool:
        return self._is_online


@pytest.mark.parametrize(("is_online", "expected"), [(True, "online"), (False, "offline")])
async def test_readiness_reports_the_internet_without_waiting_for_the_check(
    web_headers: dict[str, str], is_online: bool, expected: str
) -> None:
    browser = BrowserSettings(connectivity_check_seconds=60, _env_file=None)
    settings = dataclasses.replace(build_test_settings(), browser=browser)
    app = create_app(settings, internet_probe=_Probe(is_online=is_online))
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        first = await async_client.get("/health/ready", headers=web_headers)
        # 알아보는 일은 뒤에서 돕니다. 끝나기를 기다린 뒤 다시 묻습니다.
        await app.state.connectivity_service.drain()
        second = await async_client.get("/health/ready", headers=web_headers)

    # 처음 물을 때는 아직 모르고, 인터넷이 끊겨도 백엔드의 전체 상태에는 넣지 않습니다(WB-04).
    assert first.json()["internet"] == "unknown"
    assert second.json()["internet"] == expected


def test_unknown_route_uses_error_shape(client: TestClient) -> None:
    response = client.get("/no-such-route")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_404"


def test_api_docs_are_closed_outside_development(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
