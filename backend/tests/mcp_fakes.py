"""
@file mcp_fakes.py
@description MCP 테스트가 함께 쓰는 시험용 서버와 연결기입니다. 프로세스를 띄우지 않습니다.
@module backend.tests.mcp_fakes
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from backend.app.ports.mcp import (
    McpCallResult,
    McpConnectionError,
    McpLaunch,
    McpServerIdentity,
    McpSession,
    McpToolDefinition,
)

_QUERY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
}
_TEXT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
}


_NOTES_IDENTITY = McpServerIdentity(name="notes", version="1.0.0", protocol_version="2026-07-28")


def definition(
    name: str,
    description: str = "시험용 도구",
    *,
    input_schema: dict[str, Any] | None = None,
    title: str | None = None,
    annotations: dict[str, Any] | None = None,
) -> McpToolDefinition:
    """시험용 도구 정의를 만듭니다."""
    return McpToolDefinition(
        name=name,
        title=title,
        description=description,
        input_schema=input_schema if input_schema is not None else _QUERY_SCHEMA,
        output_schema=None,
        annotations=annotations,
    )


def notes_tools() -> list[McpToolDefinition]:
    """메모 서버의 도구 둘."""
    return [
        definition("search", "메모에서 낱말을 찾습니다."),
        definition("add_note", "메모를 하나 더합니다.", input_schema=_TEXT_SCHEMA),
    ]


@dataclass
class FakeMcpServer:
    """
    시험용 MCP 서버 하나의 상태. 테스트가 도중에 바꿀 수 있습니다.

    @param tools: 서버가 알려 주는 도구 정의
    @param identity: 서버가 스스로 알리는 정보
    @param open_error: 넘기면 띄울 때 이 까닭으로 실패합니다.
    @param break_next_list: True면 다음 목록 조회에서 연결이 끊깁니다(한 번).
    @param break_next_call: True면 다음 호출에서 연결이 끊깁니다(한 번).
    @param hold: 넘기면 호출이 이 신호가 켜질 때까지 붙잡힙니다.
    """

    tools: list[McpToolDefinition] = field(default_factory=notes_tools)
    identity: McpServerIdentity = field(default_factory=lambda: _NOTES_IDENTITY)
    open_error: str | None = None
    break_next_list: bool = False
    break_next_call: bool = False
    hold: asyncio.Event | None = None
    # 띄운 횟수, 내린 횟수, 띄울 때 받은 방법, 받은 호출.
    opened: int = 0
    closed: int = 0
    launches: list[McpLaunch] = field(default_factory=list)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    lists: int = 0
    # 호출을 시작하면 켜집니다.
    call_started: asyncio.Event = field(default_factory=asyncio.Event)


class _FakeSession:
    """시험용 서버에 붙은 세션."""

    def __init__(self, server: FakeMcpServer) -> None:
        self._server = server

    @property
    def identity(self) -> McpServerIdentity:
        return self._server.identity

    async def list_tools(self) -> list[McpToolDefinition]:
        self._server.lists += 1
        if self._server.break_next_list:
            self._server.break_next_list = False
            raise McpConnectionError("도구 목록을 받지 못했습니다: Connection closed")
        return list(self._server.tools)

    async def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout_seconds: float
    ) -> McpCallResult:
        self._server.calls.append((name, arguments))
        self._server.call_started.set()
        if self._server.break_next_call:
            self._server.break_next_call = False
            raise McpConnectionError("서버와의 연결이 끊겼습니다: Connection closed")
        if self._server.hold is not None:
            await self._server.hold.wait()
        return McpCallResult(text=f"{name} 결과", is_error=False)


class FakeMcpConnector:
    """
    시험용 연결기. 실행 파일의 이름으로 시험용 서버를 고릅니다.

    @param servers: 실행 파일의 이름과 그 서버
    """

    def __init__(self, servers: dict[str, FakeMcpServer] | None = None) -> None:
        self.servers: dict[str, FakeMcpServer] = servers if servers is not None else {}

    @asynccontextmanager
    async def open(self, launch: McpLaunch) -> AsyncIterator[McpSession]:
        server = self.servers.get(launch.executable)
        if server is None:
            raise McpConnectionError("서버를 띄우지 못했습니다: 그런 실행 파일이 없습니다")
        server.launches.append(launch)
        if server.open_error is not None:
            raise McpConnectionError(server.open_error)
        server.opened += 1
        try:
            yield _FakeSession(server)
        finally:
            server.closed += 1
