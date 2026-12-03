"""
@file schedules.py
@description router 계층(SVC-SCHD-01) — 예약 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.schedules
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.schedules import (
    ScheduleCreateBody,
    ScheduleList,
    ScheduleRunStarted,
    ScheduleUpdateBody,
    ScheduleView,
)
from backend.app.services.schedule_service import ScheduleService
from shared.domain.schedules import ScheduleKind

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/schedules",
    tags=["schedules"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_schedule_service(request: Request) -> ScheduleService:
    """앱에 실린 예약 서비스를 꺼냅니다."""
    service: ScheduleService = request.app.state.schedule_service
    return service


ServiceDependency = Annotated[ScheduleService, Depends(get_schedule_service)]


@router.get("")
async def list_schedules(
    service: ServiceDependency,
    kind: Annotated[list[ScheduleKind] | None, Query()] = None,
) -> ScheduleList:
    """예약을 먼저 돌아오는 것부터 내줍니다. 종류로 거를 수 있습니다(여러 개를 적을 수 있습니다)."""
    return await service.list_schedules(kinds=kind)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_schedule(service: ServiceDependency, body: ScheduleCreateBody) -> ScheduleView:
    """예약을 만듭니다."""
    return await service.create_schedule(body)


@router.get("/{schedule_id}")
async def get_schedule(service: ServiceDependency, schedule_id: uuid.UUID) -> ScheduleView:
    """예약 하나를 읽습니다."""
    return await service.get_schedule(schedule_id)


@router.patch("/{schedule_id}")
async def update_schedule(
    service: ServiceDependency, schedule_id: uuid.UUID, body: ScheduleUpdateBody
) -> ScheduleView:
    """예약에서 적은 항목만 고칩니다."""
    return await service.update_schedule(schedule_id, body)


@router.post("/{schedule_id}/run", status_code=status.HTTP_202_ACCEPTED)
async def run_schedule_now(
    service: ServiceDependency, schedule_id: uuid.UUID
) -> ScheduleRunStarted:
    """명령 예약을 지금 한 번 수행하게 합니다. 수행은 기다리지 않고, 결과는 상태 스트림으로 알립니다."""
    return await service.run_now(schedule_id)


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(service: ServiceDependency, schedule_id: uuid.UUID) -> Response:
    """예약 하나를 지웁니다."""
    await service.delete_schedule(schedule_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
