"""
@file setup.py
@description router 계층 — 첫 설정 화면(UI-18)이 읽고 마치는 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.setup
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.setup import SetupCompletionResponse, SetupStatusResponse
from backend.app.services.setup_service import SetupService

router = APIRouter(
    prefix="/setup",
    tags=["setup"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_setup_service(request: Request) -> SetupService:
    """앱에 실린 첫 설정 서비스를 꺼냅니다."""
    service: SetupService = request.app.state.setup_service
    return service


ServiceDependency = Annotated[SetupService, Depends(get_setup_service)]


@router.get("")
async def read_setup(service: ServiceDependency) -> SetupStatusResponse:
    """첫 설정을 마쳤는지와 이 PC의 점검, 모델의 상태를 내줍니다."""
    return await service.read()


@router.get("/completion")
async def read_setup_completion(service: ServiceDependency) -> SetupCompletionResponse:
    """첫 설정을 마쳤는지만 내줍니다. 이 PC의 점검을 기다리지 않습니다."""
    return await service.read_completion()


@router.post("/complete")
async def complete_setup(service: ServiceDependency) -> SetupStatusResponse:
    """첫 설정을 마쳤다고 적고, 적은 뒤의 상태를 내줍니다."""
    return await service.complete()
