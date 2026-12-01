"""
@file health.py
@description router 계층 — 상태 점검의 진입점입니다.
@module backend.app.routers.health
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.health import ComponentState, LivenessResponse, ReadinessResponse
from backend.app.services.health_service import HealthService

router = APIRouter(prefix="/health", tags=["health"])


def get_health_service(request: Request) -> HealthService:
    """
    앱에 실린 상태 점검 서비스를 꺼냅니다.

    @param request: 현재 요청
    @returns: 상태 점검 서비스
    """
    service: HealthService = request.app.state.health_service
    return service


@router.get("/live")
async def read_liveness() -> LivenessResponse:
    """
    프로세스가 떠 있는지 알립니다. 프로세스 감시(SCH-WATCH)가 부르며 내부 정보를 담지 않습니다.

    @returns: 떠 있으면 ok
    """
    return LivenessResponse(status=ComponentState.OK)


@router.get(
    "/ready",
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)
async def read_readiness(
    health_service: Annotated[HealthService, Depends(get_health_service)],
) -> ReadinessResponse:
    """
    백엔드와 그 주변 구성 요소의 상태를 알립니다. 웹 서버(IF-02)만 부를 수 있습니다.

    @param health_service: 상태 점검 서비스
    @returns: 구성 요소별 상태
    """
    return await health_service.check_readiness()
