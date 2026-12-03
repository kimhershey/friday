"""
@file mcp.py
@description 포트 — MCP 서버에 붙어 도구 목록을 읽고 도구를 부르는 약속입니다(EX-03).
@module backend.app.ports.mcp

MCP SDK는 이 약속을 따르는 어댑터 하나에서만 씁니다(규칙 7). 서비스는 서버가 어떤 프로세스인지 모릅니다.
"""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class McpConnectionError(Exception):
    """서버를 띄우지 못했거나, 서버가 답하지 않거나, 연결이 끊겼을 때의 오류. 비밀 값은 담지 않습니다."""


@dataclass(frozen=True)
class McpLaunch:
    """
    서버를 띄우는 방법.

    @param executable: 실행 파일
    @param arguments: 실행 파일에 넘기는 인자
    @param environment: 서버에 더 넘겨줄 환경변수(이름과 값). 기록에 남기지 않습니다.
    @param working_dir: 서버의 작업 폴더
    """

    executable: str
    arguments: tuple[str, ...]
    environment: dict[str, str]
    working_dir: Path


@dataclass(frozen=True)
class McpServerIdentity:
    """
    서버가 스스로 알린 정보.

    @param name: 서버의 이름
    @param version: 서버의 버전
    @param protocol_version: 맞춘 MCP 규격의 판
    """

    name: str | None
    version: str | None
    protocol_version: str | None


@dataclass(frozen=True)
class McpToolDefinition:
    """
    서버가 알려 준 도구 하나의 정의.

    @param name: 도구 이름
    @param title: 사람이 읽는 이름
    @param description: 설명의 전문
    @param input_schema: 인자의 JSON 스키마
    @param output_schema: 결과의 JSON 스키마
    @param annotations: 서버가 붙인 주석(참고용)
    """

    name: str
    title: str | None
    description: str | None
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    annotations: dict[str, Any] | None


@dataclass(frozen=True)
class McpCallResult:
    """
    도구를 부른 결과.

    @param text: 글로 옮긴 결과
    @param is_error: 서버가 오류라고 알렸는지
    @param omitted_blocks: 글로 옮기지 못해 뺀 덩어리(이미지, 소리 등)의 수
    """

    text: str
    is_error: bool
    omitted_blocks: int = 0


class McpSession(Protocol):
    """붙어 있는 서버 하나와 말하는 약속."""

    @property
    def identity(self) -> McpServerIdentity:
        """서버가 스스로 알린 정보."""
        ...

    async def list_tools(self) -> list[McpToolDefinition]:
        """서버의 도구 목록을 지금 다시 읽습니다(기억해 둔 것을 쓰지 않습니다)."""
        ...

    async def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout_seconds: float
    ) -> McpCallResult:
        """
        도구 하나를 부릅니다.

        @raises McpConnectionError 서버가 시간 안에 답하지 않거나 연결이 끊겼을 때
        """
        ...


class McpConnector(Protocol):
    """서버를 띄워 붙는 약속."""

    def open(self, launch: McpLaunch) -> AbstractAsyncContextManager[McpSession]:
        """
        서버를 띄우고, 붙어 있는 동안 쓸 세션을 내줍니다. 블록을 나가면 서버를 내립니다.

        들어간 작업(task)과 나가는 작업이 같아야 합니다.

        @raises McpConnectionError 서버를 띄우지 못했거나 서버가 MCP로 답하지 않을 때
        """
        ...
