"""
@file voice_status.py
@description router 계층(SVC-VOICE-06) — 음성 상태의 스트림과 현재 상태 조회의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.voice_status

스트림은 음성 상태, 화면 모드, 소리 크기 측정값을 사건 스트림(text/event-stream) 하나로 보냅니다.
받는 쪽이 연결을 끊으면 구독도 끝납니다.
"""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.voice_status import VoiceStatusSnapshot
from backend.app.services.display_service import DisplayService
from backend.app.services.status_stream_service import StatusEvent, StatusStreamService
from backend.app.services.voice_session_service import VoiceSessionService

# 사건이 없을 때 연결이 살아 있음을 알리는 간격(초).
_HEARTBEAT_SECONDS = 15.0
_HEARTBEAT_LINE = b": keep-alive\n\n"

router = APIRouter(
    prefix="/voice-status",
    tags=["voice-status"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_voice_session_service(request: Request) -> VoiceSessionService:
    """앱에 실린 음성 세션 서비스를 꺼냅니다."""
    service: VoiceSessionService = request.app.state.voice_session_service
    return service


def get_display_service(request: Request) -> DisplayService:
    """앱에 실린 화면 표시 서비스를 꺼냅니다."""
    service: DisplayService = request.app.state.display_service
    return service


def get_status_stream_service(request: Request) -> StatusStreamService:
    """앱에 실린 상태 전달 서비스를 꺼냅니다."""
    service: StatusStreamService = request.app.state.status_stream_service
    return service


VoiceDependency = Annotated[VoiceSessionService, Depends(get_voice_session_service)]
DisplayDependency = Annotated[DisplayService, Depends(get_display_service)]
StreamDependency = Annotated[StatusStreamService, Depends(get_status_stream_service)]


async def _encode_events(events: AsyncGenerator[StatusEvent | None]) -> AsyncIterator[bytes]:
    """사건을 사건 스트림의 글로 바꿉니다. 연결이 끊기면 구독도 닫습니다."""
    async with aclosing(events) as stream:
        async for event in stream:
            if event is None:
                yield _HEARTBEAT_LINE
                continue
            yield f"event: {event.name}\ndata: {event.payload.model_dump_json()}\n\n".encode()


@router.get("")
async def read_voice_status(
    voice: VoiceDependency, display: DisplayDependency
) -> VoiceStatusSnapshot:
    """지금의 음성 상태와 화면 모드를 내줍니다."""
    return VoiceStatusSnapshot(voice=voice.status, display=display.status)


@router.get("/stream", response_class=StreamingResponse)
async def stream_voice_status(stream: StreamDependency) -> StreamingResponse:
    """
    음성 상태, 화면 모드, 소리 크기 측정값을 사건 스트림으로 보냅니다.

    처음에 지금의 상태와 모드를 보내고, 그 뒤로는 바뀔 때마다 보냅니다.
    """
    return StreamingResponse(
        _encode_events(stream.subscribe(heartbeat_seconds=_HEARTBEAT_SECONDS)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
