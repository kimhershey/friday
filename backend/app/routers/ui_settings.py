"""
@file ui_settings.py
@description router 계층 — 화면 설정(테마, 표시 언어) API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.ui_settings
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.ui_settings import UiSettingsBody, UiSettingsView
from backend.app.services.ui_settings_service import UiSettingsService

router = APIRouter(
    prefix="/settings/ui",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_ui_settings_service(request: Request) -> UiSettingsService:
    """앱에 실린 화면 설정 서비스를 꺼냅니다."""
    service: UiSettingsService = request.app.state.ui_settings_service
    return service


ServiceDependency = Annotated[UiSettingsService, Depends(get_ui_settings_service)]


@router.get("")
async def get_ui_settings(service: ServiceDependency) -> UiSettingsView:
    """화면 설정을 답합니다."""
    return await service.get_settings()


@router.put("")
async def update_ui_settings(service: ServiceDependency, body: UiSettingsBody) -> UiSettingsView:
    """화면 설정에서 적은 항목만 바꿉니다."""
    return await service.update_settings(body)
