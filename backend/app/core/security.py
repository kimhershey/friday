"""
@file security.py
@description 기반(SVC-CORE-03) — 요청이 프라이데이의 내부 프로세스에서 왔는지 확인합니다(NF-08).
@module backend.app.core.security

로그인이 없으므로(R12) 백엔드는 연결마다 정해진 서비스 토큰으로 요청을 확인합니다.
화면 토큰의 확인은 웹 서버가 맡습니다(`web/src/common/server/screenAccess.ts`).
"""

from typing import Annotated

from fastapi import Depends, Header, Request, WebSocket, status

from backend.app.core.errors import ApiError
from backend.app.core.settings import BackendSettings
from shared.protocol.service_token import extract_bearer_token, verify_service_token


def get_settings(request: Request) -> BackendSettings:
    """
    앱에 실린 설정을 꺼냅니다.

    @param request: 현재 요청
    @returns: 백엔드 설정
    """
    settings: BackendSettings = request.app.state.settings
    return settings


def require_web_service_token(
    settings: Annotated[BackendSettings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """
    IF-02(웹 → 백엔드)의 서비스 토큰을 확인합니다. router의 의존성으로 씁니다.

    @param settings: 백엔드 설정
    @param authorization: 요청의 Authorization 머리말
    @raises ApiError: 토큰이 없거나 틀릴 때(401)
    """
    presented = extract_bearer_token(authorization)
    expected = settings.web_link.token.get_secret_value()
    if not verify_service_token(presented, expected):
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "service_token_invalid",
            "서비스 토큰이 없거나 맞지 않습니다",
        )


def is_agent_link_authorized(websocket: WebSocket) -> bool:
    """
    IF-03(호스트 에이전트 ↔ 백엔드) 연결 요청의 서비스 토큰을 확인합니다.

    @param websocket: 연결을 요청한 소켓(아직 받아들이기 전)
    @returns: 토큰이 맞으면 True
    """
    settings: BackendSettings = websocket.app.state.settings
    presented = extract_bearer_token(websocket.headers.get("authorization"))
    expected = settings.agent_link.token.get_secret_value()
    return verify_service_token(presented, expected)
