"""
@file test_mcp_connections.py
@description MCP 연결 서비스가 서버를 한 번만 띄워 다시 쓰고, 끊기면 새로 띄우고, 그만둔 호출과 함께 서버를 내리는지 확인합니다.
@module backend.tests.test_mcp_connections
"""

import asyncio
from pathlib import Path

import pytest

from backend.app.ports.mcp import McpConnectionError, McpLaunch
from backend.app.services.mcp_connection_service import McpConnectionService
from backend.tests.mcp_fakes import FakeMcpConnector, FakeMcpServer

_WAIT_SECONDS = 5.0


def _launch(executable: str = "notes-server", *arguments: str) -> McpLaunch:
    return McpLaunch(
        executable=executable, arguments=arguments, environment={}, working_dir=Path("notes")
    )


def _kit() -> tuple[McpConnectionService, FakeMcpServer]:
    server = FakeMcpServer()
    return McpConnectionService(FakeMcpConnector({"notes-server": server})), server


async def _until_closed(server: FakeMcpServer, count: int) -> None:
    """서버가 정한 횟수만큼 내려갈 때까지 기다립니다."""
    async with asyncio.timeout(_WAIT_SECONDS):
        while server.closed < count:
            await asyncio.sleep(0.01)


async def test_server_is_started_once_and_reused() -> None:
    service, server = _kit()

    first = await service.inspect("notes", _launch())
    await service.inspect("notes", _launch())
    result = await service.call_tool(
        "notes", _launch(), "search", {"query": "회의"}, timeout_seconds=_WAIT_SECONDS
    )

    assert [tool.name for tool in first.tools] == ["search", "add_note"]
    assert first.identity.name == "notes"
    assert result.text == "search 결과"
    assert server.calls == [("search", {"query": "회의"})]
    assert (server.opened, server.closed) == (1, 0)
    assert service.is_connected("notes")
    await service.aclose()
    assert server.closed == 1
    assert not service.is_connected("notes")


async def test_start_failure_is_reported_and_tried_again_next_time() -> None:
    service, server = _kit()
    server.open_error = "서버를 띄우지 못했습니다: 그런 파일이 없습니다"

    with pytest.raises(McpConnectionError, match="띄우지 못했습니다"):
        await service.inspect("notes", _launch())
    assert not service.is_connected("notes")

    server.open_error = None
    inspection = await service.inspect("notes", _launch())

    assert len(inspection.tools) == 2
    assert len(server.launches) == 2
    await service.aclose()


async def test_a_dead_server_is_restarted_once_when_reading_the_list() -> None:
    service, server = _kit()
    await service.inspect("notes", _launch())
    server.break_next_list = True

    inspection = await service.inspect("notes", _launch())

    # 읽기는 두 번 해도 되므로, 붙어 있던 서버가 죽었으면 새로 띄워 다시 읽습니다.
    assert len(inspection.tools) == 2
    assert (server.opened, server.closed) == (2, 1)
    await service.aclose()


async def test_first_start_is_not_retried() -> None:
    service, server = _kit()
    server.break_next_list = True

    with pytest.raises(McpConnectionError):
        await service.inspect("notes", _launch())

    assert server.opened == 1
    await service.aclose()


async def test_a_broken_call_is_not_repeated() -> None:
    service, server = _kit()
    await service.inspect("notes", _launch())
    server.break_next_call = True

    with pytest.raises(McpConnectionError, match="끊겼습니다"):
        await service.call_tool(
            "notes", _launch(), "add_note", {"text": "장보기"}, timeout_seconds=_WAIT_SECONDS
        )

    # 두 번 수행될 수 있으므로 다시 부르지 않습니다. 끊긴 서버는 내리고, 다음 요청 때 새로 띄웁니다.
    assert server.calls == [("add_note", {"text": "장보기"})]
    await _until_closed(server, 1)
    assert not service.is_connected("notes")

    await service.inspect("notes", _launch())
    assert server.opened == 2
    await service.aclose()


async def test_changed_launch_replaces_the_running_server() -> None:
    service, server = _kit()
    await service.inspect("notes", _launch("notes-server", "--old"))

    await service.inspect("notes", _launch("notes-server", "--new"))

    await _until_closed(server, 1)
    assert server.opened == 2
    assert [launch.arguments for launch in server.launches] == [("--old",), ("--new",)]
    await service.aclose()


async def test_cancelling_a_running_call_takes_the_server_down() -> None:
    service, server = _kit()
    server.hold = asyncio.Event()
    await service.inspect("notes", _launch())

    call = asyncio.create_task(
        service.call_tool("notes", _launch(), "search", {"query": "a"}, timeout_seconds=60)
    )
    await asyncio.wait_for(server.call_started.wait(), _WAIT_SECONDS)
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call

    # 그만둔 호출이 서버에서 계속 돌지 않게 서버를 내립니다.
    await _until_closed(server, 1)
    assert not service.is_connected("notes")
    await service.aclose()


async def test_cancelling_a_waiting_request_leaves_the_server_running() -> None:
    service, server = _kit()
    server.hold = asyncio.Event()
    await service.inspect("notes", _launch())

    running = asyncio.create_task(
        service.call_tool("notes", _launch(), "search", {"query": "a"}, timeout_seconds=60)
    )
    await asyncio.wait_for(server.call_started.wait(), _WAIT_SECONDS)
    waiting = asyncio.create_task(service.inspect("notes", _launch()))
    await asyncio.sleep(0.05)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    server.hold.set()

    result = await asyncio.wait_for(running, _WAIT_SECONDS)

    assert result.text == "search 결과"
    assert (server.opened, server.closed) == (1, 0)
    # 그만둔 요청은 서버에 넘기지 않습니다.
    assert server.lists == 1
    await service.aclose()


async def test_closing_a_server_fails_what_was_running() -> None:
    service, server = _kit()
    server.hold = asyncio.Event()
    await service.inspect("notes", _launch())
    call = asyncio.create_task(
        service.call_tool("notes", _launch(), "search", {"query": "a"}, timeout_seconds=60)
    )
    await asyncio.wait_for(server.call_started.wait(), _WAIT_SECONDS)

    service.close("notes")

    with pytest.raises(McpConnectionError):
        await asyncio.wait_for(call, _WAIT_SECONDS)
    await service.aclose()
    assert server.closed == 1


async def test_servers_are_kept_apart() -> None:
    notes, files = FakeMcpServer(), FakeMcpServer()
    service = McpConnectionService(FakeMcpConnector({"notes-server": notes, "files-server": files}))

    await service.inspect("notes", _launch("notes-server"))
    await service.inspect("files", _launch("files-server"))
    service.close("notes")
    await _until_closed(notes, 1)

    assert not service.is_connected("notes")
    assert service.is_connected("files")
    await service.aclose()
    assert files.closed == 1
