"""
@file mcp_sdk_connector.py
@description adapter 계층 — 공식 MCP SDK로 이 PC의 서버 프로세스를 띄워 표준 입출력으로 붙습니다(EX-03).
@module backend.app.adapters.mcp_sdk_connector

MCP SDK를 쓰는 곳은 이 파일 하나입니다(규칙 7). 셸을 거치지 않고 실행 파일과 인자를 그대로 넘깁니다.
서버에는 SDK가 고른 기본 환경변수와 사용자가 이름을 적어 준 환경변수만 넘어갑니다.
서버가 더 요구하는 입력(추가 질문, 모델 호출)은 받지 않습니다.
"""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
from mcp import Client, MCPError, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import (
    CONNECTION_CLOSED,
    REQUEST_TIMEOUT,
    CallToolResult,
    EmbeddedResource,
    ResourceLink,
    TextContent,
)
from mcp.types import TextResourceContents as TextResource
from mcp.types import Tool as SdkTool

from backend.app.ports.mcp import (
    McpCallResult,
    McpConnectionError,
    McpLaunch,
    McpServerIdentity,
    McpSession,
    McpToolDefinition,
)

# SDK는 서버가 보낸 줄을 읽지 못하면 그 줄을 로그에 적습니다. 서버가 낸 내용이 백엔드의 로그에 남지 않게 끕니다.
logging.getLogger("mcp").setLevel(logging.CRITICAL)

# 도구 목록을 쪽으로 나눠 주는 서버에서 따라가는 쪽의 최대 수. 끝없이 주는 서버를 막습니다.
_MAX_LIST_PAGES = 20

# 붙거나 부르다 실패했을 때 연결이 못 쓰게 됐다고 보는 오류.
_BROKEN_ERRORS = (
    OSError,
    ValueError,
    TimeoutError,
    anyio.BrokenResourceError,
    anyio.ClosedResourceError,
    anyio.EndOfStream,
)

# 서버가 답한 오류가 아니라 SDK가 연결이 끊기거나 답이 없을 때 만드는 오류의 번호.
_CONNECTION_CODES = frozenset({CONNECTION_CLOSED, REQUEST_TIMEOUT})

_START_FAILED = "서버를 띄우지 못했습니다: {reason}"
_START_TIMED_OUT = "서버가 {seconds:g}초 안에 MCP로 답하지 않았습니다"
_LIST_FAILED = "도구 목록을 받지 못했습니다: {reason}"
_CALL_BROKEN = "서버와의 연결이 끊겼습니다: {reason}"
_CALL_TIMED_OUT = "서버가 {seconds:g}초 안에 답하지 않았습니다"
_EMPTY_RESULT = "(결과에 글이 없습니다)"


class SdkMcpConnector:
    """MCP SDK의 표준 입출력 연결을 쓰는 연결기."""

    def __init__(self, *, connect_timeout_seconds: float) -> None:
        """
        @param connect_timeout_seconds: 서버를 띄워 첫 답을 받을 때까지, 그리고 도구 목록을 기다리는 시간(초)
        """
        self._timeout = connect_timeout_seconds

    @asynccontextmanager
    async def open(self, launch: McpLaunch) -> AsyncIterator[McpSession]:
        """
        서버를 띄우고, 붙어 있는 동안 쓸 세션을 내줍니다. 블록을 나가면 서버를 내립니다.

        @raises McpConnectionError 서버를 띄우지 못했거나 서버가 MCP로 답하지 않을 때
        """
        parameters = StdioServerParameters(
            command=launch.executable,
            args=list(launch.arguments),
            env=dict(launch.environment),
            cwd=launch.working_dir,
        )
        try:
            # 서버마다 따로 주는 작업 폴더입니다. 없으면 만듭니다.
            launch.working_dir.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise McpConnectionError(_START_FAILED.format(reason=_reason(error))) from error

        # 서버가 표준 오류로 내는 글은 버립니다. 백엔드의 로그에 섞이면 안 되는 값이 들어 있을 수 있습니다.
        # 버리는 곳(null 장치)을 여는 일은 기다리지 않으므로 그대로 엽니다.
        with Path(os.devnull).open("w", encoding="utf-8") as sink:  # noqa: ASYNC230
            client = Client(
                stdio_client(parameters, errlog=sink),
                read_timeout_seconds=self._timeout,
                # 도구 목록은 부를 때마다 서버에서 다시 읽습니다. 기억해 둔 목록으로 대조하지 않습니다.
                cache=None,
            )
            async with AsyncExitStack() as stack:
                await self._enter(stack, client)
                yield _SdkSession(client, list_timeout_seconds=self._timeout)

    async def _enter(self, stack: AsyncExitStack, client: Client) -> None:
        """
        서버 프로세스를 띄우고 첫 인사를 마칩니다. 실패하면 까닭을 연결 오류로 바꿉니다.

        @raises McpConnectionError 서버를 띄우지 못했거나 서버가 MCP로 답하지 않을 때
        """
        try:
            async with asyncio.timeout(self._timeout):
                await stack.enter_async_context(client)
        except TimeoutError as error:
            message = _START_TIMED_OUT.format(seconds=self._timeout)
            raise McpConnectionError(message) from error
        except (MCPError, *_BROKEN_ERRORS) as error:
            raise McpConnectionError(_START_FAILED.format(reason=_reason(error))) from error
        except BaseExceptionGroup as group:
            # SDK의 작업 묶음이 오류를 묶어서 올릴 때가 있습니다. 취소는 그대로 올립니다.
            if group.subgroup(asyncio.CancelledError) is not None:
                raise
            reason = _reason(_first_leaf(group))
            raise McpConnectionError(_START_FAILED.format(reason=reason)) from group


class _SdkSession:
    """붙어 있는 서버 하나."""

    def __init__(self, client: Client, *, list_timeout_seconds: float) -> None:
        self._client = client
        self._list_timeout = list_timeout_seconds

    @property
    def identity(self) -> McpServerIdentity:
        """서버가 스스로 알린 정보."""
        info = self._client.server_info
        return McpServerIdentity(
            name=info.name if info is not None else None,
            version=info.version if info is not None else None,
            protocol_version=self._client.protocol_version,
        )

    async def list_tools(self) -> list[McpToolDefinition]:
        """서버의 도구 목록을 지금 다시 읽습니다. 쪽으로 나눠 주면 끝까지 따라갑니다."""
        definitions: list[McpToolDefinition] = []
        cursor: str | None = None
        try:
            async with asyncio.timeout(self._list_timeout):
                for _page in range(_MAX_LIST_PAGES):
                    listing = await self._client.list_tools(cursor=cursor, cache_mode="bypass")
                    definitions.extend(_to_definition(tool) for tool in listing.tools)
                    cursor = listing.next_cursor
                    if not cursor:
                        break
        except (MCPError, *_BROKEN_ERRORS) as error:
            raise McpConnectionError(_LIST_FAILED.format(reason=_reason(error))) from error
        return definitions

    async def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout_seconds: float
    ) -> McpCallResult:
        """
        도구 하나를 부릅니다.

        @raises McpConnectionError 서버가 시간 안에 답하지 않거나 연결이 끊겼을 때
        """
        try:
            async with asyncio.timeout(timeout_seconds):
                result = await self._client.call_tool(
                    name, arguments, read_timeout_seconds=timeout_seconds
                )
        except TimeoutError as error:
            message = _CALL_TIMED_OUT.format(seconds=timeout_seconds)
            raise McpConnectionError(message) from error
        except MCPError as error:
            if _is_connection_error(error):
                raise McpConnectionError(_CALL_BROKEN.format(reason=_reason(error))) from error
            # 서버가 요청을 받아 오류로 답한 것은 도구의 실패입니다. 연결은 그대로 씁니다.
            return McpCallResult(text=_reason(error), is_error=True)
        except _BROKEN_ERRORS as error:
            raise McpConnectionError(_CALL_BROKEN.format(reason=_reason(error))) from error
        return _to_result(result)


def _first_leaf(error: BaseException) -> BaseException:
    """묶인 오류 속의 첫 오류를 꺼냅니다."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return error


def _reason(error: BaseException) -> str:
    """오류의 까닭을 한 줄로 냅니다."""
    if isinstance(error, MCPError):
        return error.message
    text = str(error).strip()
    return text or type(error).__name__


def _is_connection_error(error: MCPError) -> bool:
    """서버가 답한 오류가 아니라 연결이 끊겨서 SDK가 만든 오류인지."""
    return error.code in _CONNECTION_CODES


def _to_definition(tool: SdkTool) -> McpToolDefinition:
    """SDK의 도구 정의를 포트의 모양으로 옮깁니다. 주석은 규격의 열쇠 이름 그대로 둡니다."""
    annotations: dict[str, Any] | None = None
    if tool.annotations is not None:
        annotations = tool.annotations.model_dump(mode="json", by_alias=True, exclude_none=True)
    return McpToolDefinition(
        name=tool.name,
        title=tool.title,
        description=tool.description,
        input_schema=dict(tool.input_schema),
        output_schema=dict(tool.output_schema) if tool.output_schema is not None else None,
        annotations=annotations,
    )


def _to_result(result: CallToolResult) -> McpCallResult:
    """도구의 결과를 글로 옮깁니다. 글이 아닌 덩어리(이미지, 소리)는 빼고 그 수를 셉니다."""
    parts: list[str] = []
    omitted = 0
    for block in result.content:
        if isinstance(block, TextContent):
            parts.append(block.text)
        elif isinstance(block, EmbeddedResource) and isinstance(block.resource, TextResource):
            parts.append(block.resource.text)
        elif isinstance(block, ResourceLink):
            parts.append(str(block.uri))
        else:
            omitted += 1

    # 글이 하나도 없고 구조로 된 결과만 있으면 그것을 JSON으로 적습니다.
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    text = "\n".join(part for part in parts if part).strip()
    return McpCallResult(
        text=text or _EMPTY_RESULT, is_error=bool(result.is_error), omitted_blocks=omitted
    )
