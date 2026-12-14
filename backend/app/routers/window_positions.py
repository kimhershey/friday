"""
@file window_positions.py
@description router 계층 — 떠 있는 창을 옮긴 자리를 읽고, 기억하고, 처음 자리로 되돌리는 API입니다(UI-17).
@module backend.app.routers.window_positions
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.window_positions import (
    WindowPlace,
    WindowPlacesView,
    WindowPosition,
    WindowPositionsView,
)
from backend.app.services.window_position_service import WindowPositionService

router = APIRouter(
    prefix="/settings/window-positions",
    tags=["settings"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_window_position_service(request: Request) -> WindowPositionService:
    """앱에 실린 창의 자리 서비스를 꺼냅니다."""
    service: WindowPositionService = request.app.state.window_position_service
    return service


ServiceDependency = Annotated[WindowPositionService, Depends(get_window_position_service)]


@router.get("")
async def get_window_positions(service: ServiceDependency) -> WindowPositionsView:
    """기억해 둔 창의 자리를 답합니다."""
    return await service.read()


@router.get("/places")
async def get_window_places(service: ServiceDependency) -> WindowPlacesView:
    """판마다 따로 띄운 창을 옮긴 자리를 답합니다(UX-02)."""
    return await service.read_places()


@router.put("/places/{window}", responses={404: {"model": ErrorResponse}})
async def move_window_place(
    window: str, body: WindowPlace, service: ServiceDependency
) -> WindowPlacesView:
    """따로 띄운 창 하나를 옮긴 자리를 기억합니다(UX-02)."""
    return await service.move_place(window, body)


@router.put("/{window}", responses={404: {"model": ErrorResponse}})
async def move_window(
    window: str, body: WindowPosition, service: ServiceDependency
) -> WindowPositionsView:
    """창 하나를 옮긴 자리를 기억합니다."""
    return await service.move(window, body)


@router.delete("")
async def reset_window_positions(service: ServiceDependency) -> WindowPositionsView:
    """기억해 둔 자리를 모두(한 화면 안의 자리와 따로 띄운 창의 자리) 지워, 창이 처음 자리에 뜨게 합니다."""
    return await service.reset()
