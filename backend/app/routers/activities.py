"""
@file activities.py
@description router 계층(SVC-TOOL-07) — 활동 기록 API의 진입점입니다. 읽기만 있고, 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.activities
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.activities import ActivityList, ActivityView
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.activity_service import ActivityQuery, ActivityService
from shared.domain.tools import ApprovalStatus, ExecutionOutcome, PermissionGrade

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
}
# 한 번에 내주는 최대 건수와 찾는 말의 최대 길이.
_MAX_PAGE = 200
_MAX_QUERY_CHARACTERS = 200

router = APIRouter(
    prefix="/activities",
    tags=["activities"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_activity_service(request: Request) -> ActivityService:
    """앱에 실린 활동 기록 서비스를 꺼냅니다."""
    service: ActivityService = request.app.state.activity_service
    return service


ServiceDependency = Annotated[ActivityService, Depends(get_activity_service)]


@router.get("")
async def list_activities(
    service: ServiceDependency,
    outcome: Annotated[list[ExecutionOutcome] | None, Query()] = None,
    approval: Annotated[list[ApprovalStatus] | None, Query()] = None,
    grade: Annotated[list[PermissionGrade] | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=_MAX_QUERY_CHARACTERS)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=_MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ActivityList:
    """활동 기록을 새것부터 내줍니다. 결과, 승인, 등급, 찾는 말, 기간으로 거를 수 있습니다."""
    query = ActivityQuery(
        outcomes=tuple(outcome or ()),
        approval_statuses=tuple(approval or ()),
        grades=tuple(grade or ()),
        text=(q or "").strip() or None,
        since=since,
        until=until,
    )
    return await service.list_activities(query, limit=limit, offset=offset)


@router.get("/{activity_id}")
async def get_activity(service: ServiceDependency, activity_id: uuid.UUID) -> ActivityView:
    """활동 기록 한 건을 내줍니다."""
    return await service.get_activity(activity_id)
