"""
@file yield_settings.py
@description router 계층 — GPU를 양보하는 규칙(양보하는 방식, 양보할 프로그램) API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다(NF-03).
@module backend.app.routers.yield_settings
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.yield_settings import (
    YieldCandidatesView,
    YieldSettingsBody,
    YieldSettingsView,
)
from backend.app.services.yield_settings_service import YieldSettingsService

router = APIRouter(
    prefix="/settings/yield",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_yield_settings_service(request: Request) -> YieldSettingsService:
    """앱에 실린 양보 설정 서비스를 꺼냅니다."""
    service: YieldSettingsService = request.app.state.yield_settings_service
    return service


ServiceDependency = Annotated[YieldSettingsService, Depends(get_yield_settings_service)]


@router.get("")
async def get_yield_settings(service: ServiceDependency) -> YieldSettingsView:
    """양보하는 규칙을 답합니다."""
    return await service.get_settings()


@router.put("", responses={422: {"model": ErrorResponse}})
async def update_yield_settings(
    service: ServiceDependency, body: YieldSettingsBody
) -> YieldSettingsView:
    """양보하는 규칙에서 적은 항목만 바꿉니다."""
    return await service.update_settings(body)


@router.get("/candidates")
async def list_yield_candidates(service: ServiceDependency) -> YieldCandidatesView:
    """양보할 프로그램으로 고를 만한, 지금 켜져 있는 프로그램을 답합니다."""
    return await service.list_candidates()
