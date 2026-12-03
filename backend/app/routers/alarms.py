"""
@file alarms.py
@description router 계층(SVC-SCHD-03) — 주 화면의 알림 판이 쓰는 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.alarms

울리는 알람과 알림의 목록, 예약을 수행한 결과의 목록은 상태 스트림(IF-14)으로 알립니다.
여기서는 화면의 단추가 하는 일만 받습니다. 끄기, 조금 뒤로 미루기, 결과 카드 닫기입니다.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.alarms import SnoozeBody, SnoozeView
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.alarm_service import AlarmService
from backend.app.services.schedule_notice_service import ScheduleNoticeService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/alarms",
    tags=["alarms"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_alarm_service(request: Request) -> AlarmService:
    """앱에 실린 알람 서비스를 꺼냅니다."""
    service: AlarmService = request.app.state.alarm_service
    return service


def get_notice_service(request: Request) -> ScheduleNoticeService:
    """앱에 실린, 알람과 예약을 알리는 서비스를 꺼냅니다."""
    service: ScheduleNoticeService = request.app.state.schedule_notice_service
    return service


AlarmDependency = Annotated[AlarmService, Depends(get_alarm_service)]
NoticeDependency = Annotated[ScheduleNoticeService, Depends(get_notice_service)]


@router.post("/{run_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_alarm(service: AlarmDependency, run_id: uuid.UUID) -> Response:
    """울리고 있는 알람이나 알림 하나를 끕니다."""
    await service.dismiss_one(run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{run_id}/snooze")
async def snooze_alarm(
    service: AlarmDependency, run_id: uuid.UUID, body: SnoozeBody | None = None
) -> SnoozeView:
    """울리고 있는 알람이나 알림 하나를 조금 뒤로 미룹니다. 시간을 적지 않으면 기본값만큼 미룹니다."""
    minutes = body.minutes if body is not None else None
    return SnoozeView(minutes=await service.snooze_one(run_id, minutes))


@router.delete("/results/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_result(service: NoticeDependency, run_id: uuid.UUID) -> Response:
    """화면에 띄워 둔 결과 카드 하나를 닫습니다. 수행 기록은 그대로 남습니다."""
    service.dismiss_result(run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
