"""
@file quiet_hours.py
@description router 계층 — 조용한 시간 설정 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.quiet_hours
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.quiet_hours import QuietHoursBody, QuietHoursView
from backend.app.services.quiet_hours_service import QuietHoursService

router = APIRouter(
    prefix="/settings/quiet-hours",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_quiet_hours_service(request: Request) -> QuietHoursService:
    """앱에 실린 조용한 시간 서비스를 꺼냅니다."""
    service: QuietHoursService = request.app.state.quiet_hours_service
    return service


ServiceDependency = Annotated[QuietHoursService, Depends(get_quiet_hours_service)]


@router.get("")
async def get_quiet_hours(service: ServiceDependency) -> QuietHoursView:
    """조용한 시간의 설정을 답합니다."""
    return await service.get_settings()


@router.put("", responses={422: {"model": ErrorResponse}})
async def update_quiet_hours(service: ServiceDependency, body: QuietHoursBody) -> QuietHoursView:
    """조용한 시간에서 적은 항목만 바꿉니다."""
    return await service.update_settings(body)
