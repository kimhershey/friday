"""
@file mcp.py
@description MCP 서버 등록부(EX-03) — 서버 목록, 등록, 검토 API의 요청과 응답 모양입니다.
@module backend.app.schemas.mcp

화면의 도구 창(FW-06)의 MCP 서버 탭이 쓰는 값입니다. 환경변수는 이름만 오가고 값은 오가지 않습니다(규칙 8).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.mcp import (
    MAX_COMMAND_CHARACTERS,
    MAX_ENV_NAMES,
    McpServerStatus,
    McpToolState,
    McpTransport,
)
from shared.domain.tools import PermissionGrade

# 한 번의 검토에 담는 도구의 최대 수.
_MAX_REVIEW_ITEMS = 1000


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class McpToolView(_Schema):
    """
    MCP 서버가 알려 준 도구 하나와 검토 결과.

    @param name: 서버가 알려 준 도구 이름
    @param qualified_name: 모델이 부르는 이름(서버 이름을 앞에 붙인 것)
    @param title: 서버가 붙인 사람이 읽는 이름
    @param description: 설명의 전문. 줄이지 않습니다.
    @param input_schema: 인자의 JSON 스키마
    @param output_schema: 결과의 JSON 스키마
    @param annotations: 서버가 붙인 주석. 참고로만 보이고 등급에는 쓰지 않습니다.
    @param state: 상태(검토 전, 승인, 제외, 정의가 바뀜, 쓸 수 없음)
    @param grade: 사용자가 정한 등급. 정한 적이 없으면 None
    @param definition_hash: 마지막으로 조회한 정의의 해시. 검토할 때 본 정의를 가리키는 데 씁니다.
    """

    name: str
    qualified_name: str
    title: str | None
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    annotations: dict[str, Any] | None
    state: McpToolState
    grade: PermissionGrade | None
    definition_hash: str


class McpServerView(_Schema):
    """
    등록한 MCP 서버 하나.

    @param id: 서버의 번호
    @param name: 사용자가 붙인 이름. 도구 이름의 앞머리가 됩니다.
    @param transport: 서버와 말하는 길
    @param executable: 서버를 띄우는 실행 파일
    @param arguments: 실행 파일에 넘기는 인자. 줄이지 않습니다.
    @param env_names: 서버에 넘겨주는 환경변수의 이름
    @param uses_network: 사용자가 "PC 밖과 통신한다"고 표시했는지
    @param status: 상태(검토 필요, 쓰는 중, 꺼 둠)
    @param is_connected: 서버 프로세스가 지금 떠서 붙어 있는지
    @param reported_name: 서버가 스스로 알린 이름
    @param reported_version: 서버가 스스로 알린 버전
    @param protocol_version: 맞춘 MCP 규격의 판
    @param last_error: 마지막으로 조회하다 난 오류. 없으면 None
    @param inspected_at: 마지막으로 도구 목록을 조회한 시각
    @param tools: 서버의 도구(이름 순서)
    """

    id: uuid.UUID
    name: str
    transport: McpTransport
    executable: str
    arguments: list[str]
    env_names: list[str]
    uses_network: bool
    status: McpServerStatus
    is_connected: bool
    reported_name: str | None
    reported_version: str | None
    protocol_version: str | None
    last_error: str | None
    inspected_at: datetime | None
    tools: list[McpToolView]


class McpServerList(_Schema):
    """
    @param items: 등록한 서버(이름 순서)
    """

    items: list[McpServerView]


class McpServerCreate(_Schema):
    """
    서버 등록 요청.

    @param name: 서버 이름(영문 소문자로 시작, 32자까지)
    @param command: 서버를 띄우는 명령 한 줄. 셸을 거치지 않고 실행 파일과 인자로 나눕니다.
    @param env_names: 서버에 넘겨줄 환경변수의 이름. 값은 백엔드의 환경에서 읽습니다.
    @param uses_network: PC 밖과 통신하는 서버인지
    """

    name: Annotated[str, Field(min_length=1, max_length=32)]
    command: Annotated[str, Field(min_length=1, max_length=MAX_COMMAND_CHARACTERS)]
    env_names: Annotated[list[str], Field(max_length=MAX_ENV_NAMES)] = Field(default_factory=list)
    uses_network: bool = False


class McpToolReview(_Schema):
    """
    도구 하나의 검토 결과.

    @param name: 서버가 알려 준 도구 이름
    @param use: 쓸지
    @param grade: 쓸 때의 등급(0~3). 쓰지 않으면 비웁니다.
    @param definition_hash: 검토하며 본 정의의 해시. 그사이 정의가 바뀌었으면 받지 않습니다.
    """

    name: Annotated[str, Field(min_length=1, max_length=200)]
    use: bool
    grade: PermissionGrade | None = None
    definition_hash: Annotated[str, Field(min_length=64, max_length=64)]


class McpServerReview(_Schema):
    """
    @param tools: 검토한 도구들. 적지 않은 도구는 그대로 둡니다.
    """

    tools: Annotated[list[McpToolReview], Field(min_length=1, max_length=_MAX_REVIEW_ITEMS)]


class McpServerPatch(_Schema):
    """
    서버 설정 바꾸기. 비운 항목은 그대로 둡니다.

    @param enabled: 켤지 끌지
    @param uses_network: PC 밖과 통신하는 서버인지
    """

    enabled: bool | None = None
    uses_network: bool | None = None
