"""
@file training_samples.py
@description router 계층(SVC-FB-06) — 학습 표본 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.training_samples
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.samples import SampleDecisionBody, SampleList, SampleView
from backend.app.services.sample_service import SampleService
from shared.domain.feedback import SampleStatus

_MAX_PAGE_SIZE = 100
_DEFAULT_PAGE_SIZE = 50

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/training-samples",
    tags=["training-samples"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_sample_service(request: Request) -> SampleService:
    """앱에 실린 학습 표본 서비스를 꺼냅니다."""
    service: SampleService = request.app.state.sample_service
    return service


ServiceDependency = Annotated[SampleService, Depends(get_sample_service)]


@router.get("")
async def list_training_samples(
    service: ServiceDependency,
    statuses: Annotated[list[SampleStatus] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=_MAX_PAGE_SIZE)] = _DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SampleList:
    """고른 상태의 표본과 상태마다의 수를 내줍니다. 상태를 적지 않으면 수만 내줍니다."""
    return await service.list_samples(statuses or [], limit=limit, offset=offset)


@router.patch("/{sample_id}")
async def decide_training_sample(
    sample_id: uuid.UUID, service: ServiceDependency, body: SampleDecisionBody
) -> SampleView:
    """검토 화면의 결정(확정, 제외, 평가 문항으로, 다시 후보로)을 표본에 남깁니다."""
    return await service.decide(sample_id, body)
