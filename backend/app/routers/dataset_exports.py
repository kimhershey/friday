"""
@file dataset_exports.py
@description router 계층(SVC-FB-08) — 학습 데이터 내보내기 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.dataset_exports
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.dataset_exports import (
    DatasetExportListView,
    DatasetExportView,
    ExportPreviewView,
    MaskedPhrasesBody,
    MaskedPhrasesView,
)
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.dataset_export_service import DatasetExportService
from backend.app.services.export_preview_service import ExportPreviewService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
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


def get_dataset_export_service(request: Request) -> DatasetExportService:
    """앱에 실린 학습 데이터 묶음 서비스를 꺼냅니다."""
    service: DatasetExportService = request.app.state.dataset_export_service
    return service


PreviewDependency = Annotated[ExportPreviewService, Depends(get_export_preview_service)]
ExportDependency = Annotated[DatasetExportService, Depends(get_dataset_export_service)]


@router.get("")
async def list_dataset_exports(service: ExportDependency) -> DatasetExportListView:
    """만든 묶음의 목록과 다음에 만들 버전을 내줍니다."""
    return await service.list_exports()


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_dataset_export(service: ExportDependency) -> DatasetExportView:
    """새 묶음을 만드는 작업을 등록합니다. 파일은 작업 실행기가 만듭니다."""
    return await service.create()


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


@router.post("/{export_id}/cancel")
async def cancel_dataset_export(
    service: ExportDependency, export_id: uuid.UUID
) -> DatasetExportView:
    """만드는 중인 묶음을 멈춥니다."""
    return await service.cancel(export_id)


@router.delete("/{export_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dataset_export(service: ExportDependency, export_id: uuid.UUID) -> Response:
    """묶음의 파일을 지우고 목록에서 뺍니다."""
    await service.delete(export_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
