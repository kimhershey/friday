"""
@file host_link.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드와 호스트 에이전트 사이(IF-03)의 메시지입니다.
@module shared.protocol.host_link

지금은 연결을 맺고 유지하는 메시지만 있습니다. 음성, 명령, 상태, 소리 크기
메시지는 해당 구현 단계에서 종류를 더합니다.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# 호스트 에이전트 → 백엔드
KIND_HOST_HELLO = "host.hello"
# 백엔드 → 호스트 에이전트
KIND_HOST_WELCOME = "host.welcome"
# 양방향
KIND_LINK_PING = "link.ping"
KIND_LINK_PONG = "link.pong"
KIND_LINK_ERROR = "link.error"

# 연결 경로. 서버와 클라이언트가 같은 값을 쓰도록 규약에 둡니다.
HOST_LINK_PATH = "/links/host"


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HostHello(_Message):
    """
    호스트 에이전트가 연결 직후 보내는 자기소개.

    @param agent_version: 호스트 에이전트의 버전
    @param platform: 운영체제 이름(예: win32)
    @param capabilities: 이 호스트 에이전트가 수행할 수 있는 기능 이름 목록
    """

    agent_version: str
    platform: str
    capabilities: list[str] = Field(default_factory=list)


class HostWelcome(_Message):
    """
    백엔드가 자기소개를 받아들였음을 알리는 답.

    @param server_time: 백엔드의 현재 시각(UTC)
    @param heartbeat_seconds: 호스트 에이전트가 ping을 보낼 간격
    """

    server_time: datetime
    heartbeat_seconds: float


class LinkPing(_Message):
    """연결이 살아 있는지 묻는 메시지."""


class LinkPong(_Message):
    """ping에 대한 답."""


class LinkError(_Message):
    """
    규약 오류를 상대에게 알리는 메시지.

    @param code: 오류 코드
    @param detail: 사람이 읽는 설명. 비밀 값은 넣지 않습니다.
    """

    code: str
    detail: str
