"""
@file permission_settings.py
@description router 계층 — 권한 설정(승인의 대답을 기다리는 시간, 열어도 되는 내부 주소) API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.permission_settings
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.permission_settings import PermissionSettingsBody, PermissionSettingsView
from backend.app.services.permission_settings_service import PermissionSettingsService

router = APIRouter(
    prefix="/settings/permissions",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_permission_settings_service(request: Request) -> PermissionSettingsService:
    """앱에 실린 권한 설정 서비스를 꺼냅니다."""
    service: PermissionSettingsService = request.app.state.permission_settings_service
    return service


ServiceDependency = Annotated[PermissionSettingsService, Depends(get_permission_settings_service)]


@router.get("")
async def get_permission_settings(service: ServiceDependency) -> PermissionSettingsView:
    """권한 설정을 답합니다."""
    return await service.get_settings()


@router.put("", responses={422: {"model": ErrorResponse}})
async def update_permission_settings(
    service: ServiceDependency, body: PermissionSettingsBody
) -> PermissionSettingsView:
    """권한 설정에서 적은 항목만 바꿉니다."""
    return await service.update_settings(body)
