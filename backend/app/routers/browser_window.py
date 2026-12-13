"""
@file browser_window.py
@description router 계층(SVC-BLT-13) — 사용자가 사이트에 직접 로그인하도록 프라이데이 Chrome 프로필의 로그인 창을 띄우는 진입점입니다(WB-06). 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.browser_window
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.browser_window_service import BrowserWindowService

router = APIRouter(
    prefix="/browser",
    tags=["browser"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_browser_window_service(request: Request) -> BrowserWindowService:
    """앱에 실린 Chrome 창 서비스를 꺼냅니다."""
    service: BrowserWindowService = request.app.state.browser_window_service
    return service


ServiceDependency = Annotated[BrowserWindowService, Depends(get_browser_window_service)]


@router.post(
    "/window",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={503: {"model": ErrorResponse}},
)
async def show_browser_window(service: ServiceDependency) -> Response:
    """
    프라이데이 Chrome 프로필로 원격 조작 없는 로그인 창을 띄웁니다. 사용자가 그 창에서 사이트에 직접
    로그인하고 창을 닫으면 프라이데이가 로그인 상태를 이어 씁니다.
    """
    await service.open_sign_in()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
