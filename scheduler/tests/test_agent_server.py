"""
@file test_agent_server.py
@description IF-08의 듣는 쪽(작업 실행기)이 토큰이 맞는 연결만 받고, 울려야 하는 알람의 목록을 보내는지 실제 WebSocket으로 확인합니다.
@module scheduler.tests.test_agent_server
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from scheduler.link.agent_server import AgentLinkServer
from shared.config.settings import SchedulerAgentLinkSettings
from shared.protocol.alarm_link import (
    KIND_ALARM_RINGING,
    KIND_SCHEDULER_QUIT,
    AlarmRinging,
    RingingAlarm,
    SchedulerQuit,
)
from shared.protocol.envelope import Envelope
from shared.protocol.service_token import build_authorization_value

_TOKEN = "s" * 43
_ALARM = RingingAlarm(
    run_id="run-1", title="기상", ringing_since=datetime(2026, 12, 3, 22, 0, tzinfo=UTC)
)


@pytest.fixture
async def server() -> AsyncIterator[AgentLinkServer]:
    """빈 포트에서 듣는 서버."""
    link = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    stop_event = asyncio.Event()
    running = asyncio.create_task(link.run(stop_event))
    await link.wait_listening()
    yield link
    stop_event.set()
    await running


def _connect(server: AgentLinkServer, token: str | None = _TOKEN) -> connect:
    headers = {"Authorization": build_authorization_value(token)} if token is not None else {}
    return connect(
        f"ws://127.0.0.1:{server.port}", additional_headers=headers, open_timeout=5, proxy=None
    )


async def _next_titles(connection: ClientConnection) -> list[str]:
    """다음 메시지를 받아 알람의 이름을 내줍니다."""
    async with asyncio.timeout(5):
        envelope = Envelope.decode(await connection.recv())
    assert envelope.kind == KIND_ALARM_RINGING
    return [alarm.title for alarm in AlarmRinging.model_validate(envelope.payload).alarms]


async def test_a_new_connection_is_told_what_is_ringing_now(server: AgentLinkServer) -> None:
    await server.show([_ALARM])

    async with _connect(server) as connection:
        assert await _next_titles(connection) == ["기상"]


async def test_changes_are_sent_to_everyone_connected(server: AgentLinkServer) -> None:
    async with _connect(server) as first, _connect(server) as second:
        assert await _next_titles(first) == []
        assert await _next_titles(second) == []

        await server.show([_ALARM])
        assert await _next_titles(first) == ["기상"]
        assert await _next_titles(second) == ["기상"]

        await server.show([])
        assert await _next_titles(first) == []


@pytest.mark.parametrize("token", [None, "x" * 43, ""])
async def test_a_connection_without_the_right_token_is_refused(
    server: AgentLinkServer, token: str | None
) -> None:
    with pytest.raises(InvalidStatus) as raised:
        async with _connect(server, token):
            pass

    assert raised.value.response.status_code == 401


async def test_a_dropped_connection_does_not_break_the_next_one(server: AgentLinkServer) -> None:
    async with _connect(server) as connection:
        await _next_titles(connection)

    # 끊긴 뒤에 목록이 바뀌어도 오류 없이 기억해 두었다가, 다시 붙으면 알려 줍니다.
    await server.show([_ALARM])
    async with _connect(server) as connection:
        assert await _next_titles(connection) == ["기상"]


async def test_a_quit_request_stops_the_scheduler() -> None:
    link = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    stop_event = asyncio.Event()
    running = asyncio.create_task(link.run(stop_event))
    await link.wait_listening()

    async with _connect(link) as connection:
        await _next_titles(connection)
        # 모르는 메시지와 규약에 맞지 않는 글은 버리고 계속 돕니다.
        await connection.send("not json")
        await connection.send(Envelope.wrap(KIND_ALARM_RINGING, AlarmRinging()).encode())
        await _keeps_running(stop_event)

        # 트레이의 "종료"입니다. 종료 신호를 받은 것과 같이 멈춥니다.
        await connection.send(Envelope.wrap(KIND_SCHEDULER_QUIT, SchedulerQuit()).encode())
        async with asyncio.timeout(5):
            await running

    assert stop_event.is_set()


async def _keeps_running(stop_event: asyncio.Event) -> None:
    """앞서 보낸 메시지가 처리될 틈을 준 뒤에도 멈추라는 신호가 켜지지 않았는지 봅니다."""
    for _ in range(20):
        await asyncio.sleep(0.01)
    assert not stop_event.is_set()
