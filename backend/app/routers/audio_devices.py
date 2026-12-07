"""
@file audio_devices.py
@description router 계층 — 소리 장치를 보고, 바꾸고, 시험 소리를 내는 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.audio_devices
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.audio_devices import AudioDevicesBody, AudioDevicesView, AudioTestToneView
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.audio_device_service import AudioDeviceService

router = APIRouter(
    prefix="/audio",
    tags=["audio"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)

_HOST_ERRORS: dict[int | str, dict[str, type[ErrorResponse]]] = {
    409: {"model": ErrorResponse},
    502: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


def get_audio_device_service(request: Request) -> AudioDeviceService:
    """앱에 실린 소리 장치 서비스를 꺼냅니다."""
    service: AudioDeviceService = request.app.state.audio_device_service
    return service


ServiceDependency = Annotated[AudioDeviceService, Depends(get_audio_device_service)]


@router.get("/devices", responses={502: {"model": ErrorResponse}})
async def read_audio_devices(service: ServiceDependency) -> AudioDevicesView:
    """소리 장치의 목록과 고른 장치, 마이크의 상태를 내줍니다."""
    return await service.read()


@router.put("/devices", responses={**_HOST_ERRORS, 422: {"model": ErrorResponse}})
async def select_audio_devices(
    service: ServiceDependency, body: AudioDevicesBody
) -> AudioDevicesView:
    """쓸 장치를 바꾸고, 바꾼 뒤의 상태를 내줍니다."""
    return await service.select(body)


@router.post("/test-tone", responses=_HOST_ERRORS)
async def play_test_tone(service: ServiceDependency) -> AudioTestToneView:
    """고른 스피커로 시험 소리를 냅니다."""
    return await service.play_test_tone()
