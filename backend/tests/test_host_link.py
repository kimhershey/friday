"""
@file test_host_link.py
@description 호스트 에이전트 연결(IF-03)의 서비스 토큰 확인과 메시지 처리를 검증합니다.
@module backend.tests.test_host_link
"""

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from shared.protocol.envelope import PROTOCOL_VERSION, Envelope
from shared.protocol.host_link import (
    HOST_LINK_PATH,
    KIND_HOST_HELLO,
    KIND_HOST_WELCOME,
    KIND_LINK_ERROR,
    KIND_LINK_PING,
    KIND_LINK_PONG,
    HostHello,
    HostWelcome,
    LinkError,
    LinkPing,
)

_HELLO = HostHello(agent_version="0.1.0", platform="win32")


def test_connection_without_token_is_refused(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(HOST_LINK_PATH):
        pass


def test_connection_with_web_token_is_refused(
    client: TestClient, web_headers: dict[str, str]
) -> None:
    # 다른 연결(IF-02)의 토큰으로는 호스트 에이전트로 붙을 수 없습니다.
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(HOST_LINK_PATH, headers=web_headers),
    ):
        pass


def test_hello_is_welcomed_and_reported_as_connected(
    client: TestClient, agent_headers: dict[str, str], web_headers: dict[str, str]
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        hello = Envelope.wrap(KIND_HOST_HELLO, _HELLO)
        websocket.send_text(hello.encode())

        welcome = Envelope.decode(websocket.receive_text())
        assert welcome.kind == KIND_HOST_WELCOME
        assert welcome.reply_to == hello.id
        assert HostWelcome.model_validate(welcome.payload).heartbeat_seconds > 0

        readiness = client.get("/health/ready", headers=web_headers).json()
        assert readiness["host_agent"] == "ok"

    # 연결이 닫히면 다시 내려간 것으로 보입니다.
    readiness = client.get("/health/ready", headers=web_headers).json()
    assert readiness["host_agent"] == "down"


def test_ping_is_answered(client: TestClient, agent_headers: dict[str, str]) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        ping = Envelope.wrap(KIND_LINK_PING, LinkPing())
        websocket.send_text(ping.encode())

        pong = Envelope.decode(websocket.receive_text())

    assert pong.kind == KIND_LINK_PONG
    assert pong.reply_to == ping.id


@pytest.mark.parametrize(
    ("raw", "expected_code"),
    [
        ("not json", "invalid_envelope"),
        (json.dumps({"kind": "host.unknown", "payload": {}}), "unknown_kind"),
        (json.dumps({"kind": KIND_HOST_HELLO, "payload": {"platform": 1}}), "invalid_payload"),
        (
            json.dumps({"kind": KIND_HOST_HELLO, "version": PROTOCOL_VERSION + 1, "payload": {}}),
            "version_mismatch",
        ),
    ],
)
def test_protocol_errors_are_reported(
    client: TestClient, agent_headers: dict[str, str], raw: str, expected_code: str
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        websocket.send_text(raw)

        reply = Envelope.decode(websocket.receive_text())

    assert reply.kind == KIND_LINK_ERROR
    assert LinkError.model_validate(reply.payload).code == expected_code


def test_connection_is_closed_after_repeated_errors(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        for _ in range(5):
            websocket.send_text("not json")
            websocket.receive_text()

        with pytest.raises(WebSocketDisconnect):
            websocket.receive_text()


def test_new_connection_replaces_previous_one(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as first:
        first.send_text(Envelope.wrap(KIND_HOST_HELLO, _HELLO).encode())
        first.receive_text()

        with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as second:
            second.send_text(Envelope.wrap(KIND_HOST_HELLO, _HELLO).encode())
            assert Envelope.decode(second.receive_text()).kind == KIND_HOST_WELCOME

            # 앞선 연결은 백엔드가 닫습니다.
            with pytest.raises(WebSocketDisconnect):
                first.receive_text()
