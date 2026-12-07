"""
@file hotkey_settings.py
@description router 계층 — 전역 단축키를 보고 바꾸는 API의 진입점입니다(UI-19). 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.hotkey_settings
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.hotkeys import HotkeyBody, HotkeysView
from backend.app.services.hotkey_settings_service import HotkeySettingsService

router = APIRouter(
    prefix="/settings/hotkeys",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_hotkey_settings_service(request: Request) -> HotkeySettingsService:
    """앱에 실린 전역 단축키 설정 서비스를 꺼냅니다."""
    service: HotkeySettingsService = request.app.state.hotkey_settings_service
    return service


ServiceDependency = Annotated[HotkeySettingsService, Depends(get_hotkey_settings_service)]


@router.get("", responses={502: {"model": ErrorResponse}})
async def read_hotkeys(service: ServiceDependency) -> HotkeysView:
    """일마다의 전역 단축키와 등록 여부를 내줍니다."""
    return await service.read()


@router.put(
    "",
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def update_hotkey(service: ServiceDependency, body: HotkeyBody) -> HotkeysView:
    """단축키 하나를 바꾸고, 바꾼 뒤의 상태를 내줍니다. 잡지 못한 키는 바꾸지 않습니다."""
    return await service.update(body)
