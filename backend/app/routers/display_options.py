"""
@file display_options.py
@description router 계층 — 표시 창의 설정(전체 화면 프로그램 위에 띄우기, 화면 캡처에 포함, 마크를 띄울 모니터) API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.display_options
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.display_options import DisplayOptionsBody, DisplayOptionsView
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.display_options_service import DisplayOptionsService

router = APIRouter(
    prefix="/settings/display",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_display_options_service(request: Request) -> DisplayOptionsService:
    """앱에 실린 표시 창 설정 서비스를 꺼냅니다."""
    service: DisplayOptionsService = request.app.state.display_options_service
    return service


ServiceDependency = Annotated[DisplayOptionsService, Depends(get_display_options_service)]


@router.get("", responses={502: {"model": ErrorResponse}})
async def read_display_options(service: ServiceDependency) -> DisplayOptionsView:
    """호스트 에이전트가 지금 쓰는 표시 창의 설정을 내줍니다."""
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
async def update_display_options(
    service: ServiceDependency, body: DisplayOptionsBody
) -> DisplayOptionsView:
    """표시 창의 설정에서 적은 항목만 바꾸고, 바꾼 뒤의 상태를 내줍니다."""
    return await service.update(body)
