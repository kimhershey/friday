"""
@file websocket_host_link.py
@description adapter 계층(SVC-HOST) — 호스트 에이전트 연결을 FastAPI WebSocket으로 구현합니다.
@module backend.app.adapters.websocket_host_link
"""

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from backend.app.ports.host_link_transport import HostLinkClosedError, HostLinkTransport


class WebSocketHostLink(HostLinkTransport):
    """받아들인 WebSocket 하나를 감싼 연결."""

    def __init__(self, websocket: WebSocket) -> None:
        """
        @param websocket: 이미 받아들인(accept) 소켓
        """
        self._websocket = websocket

    async def receive_text(self) -> str:
        try:
            return await self._websocket.receive_text()
        except WebSocketDisconnect as error:
            raise HostLinkClosedError from error

    async def send_text(self, text: str) -> None:
        try:
            await self._websocket.send_text(text)
        except (WebSocketDisconnect, RuntimeError) as error:
            raise HostLinkClosedError from error

    async def close(self, code: int, reason: str) -> None:
        if self._websocket.application_state is WebSocketState.DISCONNECTED:
            return
        try:
            await self._websocket.close(code=code, reason=reason)
        except RuntimeError:
            # 상대가 먼저 닫은 경우입니다. 더 할 일이 없습니다.
            return
