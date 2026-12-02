"""
@file system.py
@description router 계층 — 시스템 판이 읽는 운영 모드, GPU 메모리, 대화 모델의 API입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.system
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.system import SystemOverviewResponse
from backend.app.services.system_overview_service import SystemOverviewService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {401: {"model": ErrorResponse}}

router = APIRouter(
    prefix="/system",
    tags=["system"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_system_overview_service(request: Request) -> SystemOverviewService:
    """앱에 실린 시스템 개요 서비스를 꺼냅니다."""
    service: SystemOverviewService = request.app.state.system_overview_service
    return service


OverviewDependency = Annotated[SystemOverviewService, Depends(get_system_overview_service)]


@router.get("/overview")
async def read_overview(service: OverviewDependency) -> SystemOverviewResponse:
    """지금의 운영 모드, GPU 메모리, 대화 자리의 모델을 내줍니다."""
    return await service.read()
