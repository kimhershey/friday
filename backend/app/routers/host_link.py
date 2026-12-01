"""
@file host_link.py
@description router 계층(SVC-HOST-01) — 호스트 에이전트와의 양방향 연결(IF-03)의 진입점입니다.
@module backend.app.routers.host_link
"""

from fastapi import APIRouter, WebSocket, status

from backend.app.adapters.websocket_host_link import WebSocketHostLink
from backend.app.core.security import is_agent_link_authorized
from backend.app.services.host_connection_service import HostConnectionService
from shared.protocol.host_link import HOST_LINK_PATH

router = APIRouter(tags=["host-link"])


@router.websocket(HOST_LINK_PATH)
async def connect_host_agent(websocket: WebSocket) -> None:
    """
    호스트 에이전트의 연결을 받습니다. 서비스 토큰이 맞지 않으면 받아들이지 않습니다.

    @param websocket: 연결을 요청한 소켓
    """
    # 토큰 확인을 통과한 연결만 받아들입니다(NF-08).
    if not is_agent_link_authorized(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    service: HostConnectionService = websocket.app.state.host_connection_service
    await service.serve(WebSocketHostLink(websocket))
