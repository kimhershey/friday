"""
@file host_link_transport.py
@description 인터페이스 — 호스트 에이전트와의 양방향 연결(IF-03) 하나를 나타냅니다.
@module backend.app.ports.host_link_transport
"""

from typing import Protocol


class HostLinkClosedError(Exception):
    """상대가 연결을 닫았을 때의 오류."""


class HostLinkTransport(Protocol):
    """서비스가 연결 방식(WebSocket)을 모르고도 메시지를 주고받게 하는 약속."""

    async def receive_text(self) -> str:
        """
        메시지 하나를 받습니다.

        @returns: 받은 JSON 글
        @raises HostLinkClosedError: 연결이 닫혔을 때
        """
        ...

    async def send_text(self, text: str) -> None:
        """
        메시지 하나를 보냅니다.

        @param text: 보낼 JSON 글
        @raises HostLinkClosedError: 연결이 닫혔을 때
        """
        ...

    async def close(self, code: int, reason: str) -> None:
        """
        연결을 닫습니다.

        @param code: 닫는 이유 코드
        @param reason: 닫는 이유
        """
        ...
