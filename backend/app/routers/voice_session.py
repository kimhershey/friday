"""
@file voice_session.py
@description router 계층(SVC-VOICE) — 음성 대화를 화면에서 멈추는 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.voice_session
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.voice_turn_service import VoiceTurnService

router = APIRouter(
    prefix="/voice-session",
    tags=["voice-session"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_voice_turn_service(request: Request) -> VoiceTurnService:
    """앱에 실린 음성 턴 서비스를 꺼냅니다."""
    service: VoiceTurnService = request.app.state.voice_turn_service
    return service


ServiceDependency = Annotated[VoiceTurnService, Depends(get_voice_turn_service)]


@router.post("/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop_voice_turn(service: ServiceDependency) -> Response:
    """말하기와 답 만들기를 멈춥니다(정지 단추, AG-03). 하던 것이 없으면 아무 일도 하지 않습니다."""
    await service.stop()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
