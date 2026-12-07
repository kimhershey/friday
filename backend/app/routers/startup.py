"""
@file startup.py
@description router 계층 — 자동 시작, 깨우기 타이머, 시작할 때의 모드를 보고 바꾸는 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.startup
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.startup import StartupBody, StartupView
from backend.app.services.startup_service import StartupService

router = APIRouter(
    prefix="/startup",
    tags=["startup"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_startup_service(request: Request) -> StartupService:
    """앱에 실린 자동 시작 서비스를 꺼냅니다."""
    service: StartupService = request.app.state.startup_service
    return service


ServiceDependency = Annotated[StartupService, Depends(get_startup_service)]


@router.get("", responses={502: {"model": ErrorResponse}})
async def read_startup(service: ServiceDependency) -> StartupView:
    """자동 시작, 깨우기 타이머, 자동 로그인의 상태와 시작할 때의 모드를 내줍니다."""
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
async def update_startup(service: ServiceDependency, body: StartupBody) -> StartupView:
    """적은 설정을 바꾸고, 바꾼 뒤의 상태를 내줍니다."""
    return await service.update(body)
