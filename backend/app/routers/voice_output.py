"""
@file voice_output.py
@description router 계층 — 프라이데이가 말하는 속도와 음량 설정 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.voice_output
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.voice_output import VoiceOutputBody, VoiceOutputView
from backend.app.services.voice_output_service import VoiceOutputService

router = APIRouter(
    prefix="/settings/voice-output",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_voice_output_service(request: Request) -> VoiceOutputService:
    """앱에 실린 말하는 속도와 음량의 서비스를 꺼냅니다."""
    service: VoiceOutputService = request.app.state.voice_output_service
    return service


ServiceDependency = Annotated[VoiceOutputService, Depends(get_voice_output_service)]


@router.get("")
async def get_voice_output(service: ServiceDependency) -> VoiceOutputView:
    """말하는 속도와 음량을 답합니다."""
    return await service.get_settings()


@router.put("", responses={422: {"model": ErrorResponse}})
async def update_voice_output(service: ServiceDependency, body: VoiceOutputBody) -> VoiceOutputView:
    """말하는 속도와 음량에서 적은 항목만 바꿉니다."""
    return await service.update_settings(body)
