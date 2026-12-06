"""
@file jobs.py
@description router 계층(SVC-JOB) — 작업 창이 읽는 작업 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.jobs
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.jobs import JobDetail, JobList, JobView
from backend.app.services.job_service import JobService

# 한 번에 내주는 최대 건수.
_MAX_PAGE = 100

router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_job_service(request: Request) -> JobService:
    """앱에 실린 작업 서비스를 꺼냅니다."""
    service: JobService = request.app.state.job_service
    return service


ServiceDependency = Annotated[JobService, Depends(get_job_service)]


@router.get("")
async def list_jobs(
    service: ServiceDependency,
    limit: Annotated[int, Query(ge=1, le=_MAX_PAGE)] = 50,
) -> JobList:
    """작업을 내줍니다. 끝나지 않은 작업이 앞에 옵니다."""
    return await service.list_jobs(limit=limit)


@router.get("/{job_id}", responses={404: {"model": ErrorResponse}})
async def get_job(service: ServiceDependency, job_id: uuid.UUID) -> JobDetail:
    """작업 한 건과 그 진행 기록을 내줍니다."""
    return await service.get_job(job_id)


@router.post(
    "/{job_id}/cancel",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def cancel_job(service: ServiceDependency, job_id: uuid.UUID) -> JobView:
    """작업의 취소를 요청합니다. 기다리던 작업은 바로 취소됩니다."""
    return await service.cancel_job(job_id)
