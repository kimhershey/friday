"""
@file listening_settings.py
@description router 계층 — 듣기 설정(호출어 감도, 대답한 뒤 이어서 듣는 시간) API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.listening_settings
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.listening_settings import ListeningSettingsBody, ListeningSettingsView
from backend.app.services.listening_settings_service import ListeningSettingsService

router = APIRouter(
    prefix="/settings/listening",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_listening_settings_service(request: Request) -> ListeningSettingsService:
    """앱에 실린 듣기 설정 서비스를 꺼냅니다."""
    service: ListeningSettingsService = request.app.state.listening_settings_service
    return service


ServiceDependency = Annotated[ListeningSettingsService, Depends(get_listening_settings_service)]


@router.get("", responses={502: {"model": ErrorResponse}})
async def read_listening_settings(service: ServiceDependency) -> ListeningSettingsView:
    """호스트 에이전트가 지금 쓰는 호출어 감도와 이어서 듣는 시간을 내줍니다."""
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
async def update_listening_settings(
    service: ServiceDependency, body: ListeningSettingsBody
) -> ListeningSettingsView:
    """듣기 설정에서 적은 항목만 바꾸고, 바꾼 뒤의 상태를 내줍니다."""
    return await service.update(body)
