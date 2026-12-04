"""
@file backups.py
@description router 계층 — 백업 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다(NF-19).
@module backend.app.routers.backups
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.backups import BackupOverview, BackupSettingsBody
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.backup_service import BackupService

router = APIRouter(
    prefix="/backups",
    tags=["backups"],
    dependencies=[Depends(require_web_service_token)],
    responses={401: {"model": ErrorResponse}},
)


def get_backup_service(request: Request) -> BackupService:
    """앱에 실린 백업 서비스를 꺼냅니다."""
    service: BackupService = request.app.state.backup_service
    return service


ServiceDependency = Annotated[BackupService, Depends(get_backup_service)]


@router.get("")
async def get_backups(service: ServiceDependency) -> BackupOverview:
    """마지막 백업, 자동 백업의 주기, 백업 파일들을 답합니다."""
    return await service.overview()


@router.put("/settings", responses={422: {"model": ErrorResponse}})
async def update_backup_settings(
    service: ServiceDependency, body: BackupSettingsBody
) -> BackupOverview:
    """자동 백업의 주기를 바꿉니다."""
    return await service.update_settings(body)


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"model": ErrorResponse}},
)
async def request_backup(service: ServiceDependency) -> BackupOverview:
    """백업 작업을 큐에 넣습니다. 만드는 일은 작업 실행기가 합니다(규칙 4)."""
    return await service.request_backup()
