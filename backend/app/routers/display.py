"""
@file display.py
@description router 계층(SVC-HOST) — 프라이데이 화면의 모드와 보조 모니터에 띄울 것을 바꾸는 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.display
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.voice_status import DisplayStatus, ScreenModeBody, SecondaryViewBody
from backend.app.services.display_service import DisplayService

router = APIRouter(
    prefix="/display",
    tags=["display"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_display_service(request: Request) -> DisplayService:
    """앱에 실린 화면 표시 서비스를 꺼냅니다."""
    service: DisplayService = request.app.state.display_service
    return service


ServiceDependency = Annotated[DisplayService, Depends(get_display_service)]


@router.put("/mode")
async def set_screen_mode(body: ScreenModeBody, service: ServiceDependency) -> DisplayStatus:
    """화면 모드를 바꿉니다(UI-13)."""
    return await service.set_mode(body.mode)


@router.put("/secondary-view")
async def set_secondary_view(body: SecondaryViewBody, service: ServiceDependency) -> DisplayStatus:
    """보조 모니터에 띄울 것을 바꿉니다(UI-11, UI-12)."""
    return await service.set_secondary_view(body.view)
