"""
@file websocket_connector.py
@description 연결(HST-LINK) — websockets 라이브러리로 연결을 여는 어댑터입니다.
@module agent.link.websocket_connector
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from agent.link.ports import LinkChannel, LinkClosedError, LinkConnector


class _WebSocketChannel(LinkChannel):
    """열린 WebSocket 하나를 감싼 연결."""

    def __init__(self, connection: ClientConnection) -> None:
        self._connection = connection

    async def receive_text(self) -> str:
        try:
            message = await self._connection.recv()
        except WebSocketException as error:
            raise LinkClosedError from error
        if isinstance(message, bytes):
            return message.decode("utf-8")
        return message

    async def send_text(self, text: str) -> None:
        try:
            await self._connection.send(text)
        except WebSocketException as error:
            raise LinkClosedError from error


class WebSocketConnector(LinkConnector):
    """WebSocket으로 연결을 여는 구현."""

    def __init__(self, open_timeout_seconds: float = 5.0) -> None:
        """
        @param open_timeout_seconds: 연결이 열리기를 기다리는 시간
        """
        self._open_timeout_seconds = open_timeout_seconds

    @asynccontextmanager
    async def connect(self, url: str, headers: Mapping[str, str]) -> AsyncIterator[LinkChannel]:
        try:
            # 이 PC 안의 연결이므로 프록시 설정을 따르지 않습니다.
            connection = await connect(
                url,
                additional_headers=dict(headers),
                open_timeout=self._open_timeout_seconds,
                proxy=None,
            )
        except (OSError, TimeoutError, WebSocketException) as error:
            raise LinkClosedError from error

        try:
            yield _WebSocketChannel(connection)
        finally:
            await connection.close()
