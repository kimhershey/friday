"""
@file approvals.py
@description router 계층(SVC-APRV-02) — 승인 요청 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.approvals

화면에서 내린 승인과 거부를 받습니다. 음성 대답으로 받는 승인은 음성 턴이 승인 서비스에 직접 넘깁니다.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.approvals import ApprovalDecisionBody, ApprovalList, ApprovalView
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.approval_service import ApprovalService
from shared.domain.tools import DecisionChannel

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}
# 지난 결정을 한 번에 내주는 최대 건수.
_MAX_RESOLVED = 100

router = APIRouter(
    prefix="/approvals",
    tags=["approvals"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_approval_service(request: Request) -> ApprovalService:
    """앱에 실린 승인 서비스를 꺼냅니다."""
    service: ApprovalService = request.app.state.approval_service
    return service


ServiceDependency = Annotated[ApprovalService, Depends(get_approval_service)]


@router.get("/pending")
async def list_pending_approvals(service: ServiceDependency) -> ApprovalList:
    """지금 대답을 기다리는 승인 요청을 먼저 요청한 것부터 내줍니다."""
    return await service.list_pending()


@router.get("/resolved")
async def list_resolved_approvals(
    service: ServiceDependency,
    limit: Annotated[int, Query(ge=1, le=_MAX_RESOLVED)] = 20,
) -> ApprovalList:
    """끝난 승인 요청(지난 결정)을 새것부터 내줍니다."""
    return await service.list_resolved(limit=limit)


@router.post("/{approval_id}/decision")
async def decide_approval(
    service: ServiceDependency, approval_id: uuid.UUID, body: ApprovalDecisionBody
) -> ApprovalView:
    """기다리는 승인 요청에 화면에서 승인이나 거부로 답합니다."""
    is_approved = body.decision == "approve"
    return await service.decide(approval_id, is_approved=is_approved, via=DecisionChannel.SCREEN)
