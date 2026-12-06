"""
@file procedures.py
@description router 계층(SVC-BLT) — 저장한 절차 API의 진입점입니다(AG-07). 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.procedures

화면은 목록을 보고 지우기만 합니다. 절차를 만들고, 고치고, 실행하는 일은 대화(도구)로 합니다.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.procedures import ProcedureList
from backend.app.services.procedure_service import ProcedureService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/procedures",
    tags=["procedures"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_procedure_service(request: Request) -> ProcedureService:
    """앱에 실린 저장한 절차의 서비스를 꺼냅니다."""
    service: ProcedureService = request.app.state.procedure_service
    return service


ServiceDependency = Annotated[ProcedureService, Depends(get_procedure_service)]


@router.get("")
async def list_procedures(service: ServiceDependency) -> ProcedureList:
    """저장한 절차를 이름의 차례로 내줍니다."""
    return await service.list_procedures()


@router.delete("/{procedure_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_procedure(procedure_id: uuid.UUID, service: ServiceDependency) -> Response:
    """저장한 절차 하나를 지웁니다."""
    await service.delete(procedure_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
