"""
@file dataset_exports.py
@description router 계층(SVC-FB-08) — 학습 데이터 내보내기 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.dataset_exports
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.dataset_exports import (
    ExportPreviewView,
    MaskedPhrasesBody,
    MaskedPhrasesView,
)
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.export_preview_service import ExportPreviewService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/dataset-exports",
    tags=["dataset-exports"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_export_preview_service(request: Request) -> ExportPreviewService:
    """앱에 실린 내보내기 미리 보기 서비스를 꺼냅니다."""
    service: ExportPreviewService = request.app.state.export_preview_service
    return service


PreviewDependency = Annotated[ExportPreviewService, Depends(get_export_preview_service)]


@router.get("/preview")
async def preview_dataset_export(service: PreviewDependency) -> ExportPreviewView:
    """확정한 표본에서 가릴 곳을 찾아, 묶음에 적힐 모습을 미리 보여 줍니다."""
    return await service.preview()


@router.get("/masked-phrases")
async def get_masked_phrases(service: PreviewDependency) -> MaskedPhrasesView:
    """사용자가 등록한 가릴 문구를 내줍니다."""
    return await service.get_phrases()


@router.put("/masked-phrases")
async def set_masked_phrases(
    service: PreviewDependency, body: MaskedPhrasesBody
) -> MaskedPhrasesView:
    """가릴 문구를 통째로 바꿉니다."""
    return await service.set_phrases(body)
