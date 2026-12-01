"""
@file model_uploads.py
@description router 계층(SVC-MODEL-01) — 화면이 모델 파일을 직접 올리는 진입점입니다(IF-10).
@module backend.app.routers.model_uploads

화면이 백엔드에 직접 닿는 길은 이 경로 하나입니다(규칙 1). 서비스 토큰 대신, 웹 서버가 권한을
확인하고 내준 한 번 쓰는 올리기 표로 요청을 확인합니다(규칙 8). 표는 주소가 아니라
Authorization 머리말로 받아, 접속 기록에 남지 않게 합니다.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, status

from backend.app.routers.models import get_upload_service
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.models import UploadResult
from backend.app.services.model_upload_service import ModelUploadService
from shared.protocol.service_token import extract_bearer_token

router = APIRouter(
    prefix="/uploads",
    tags=["uploads"],
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}},
)


@router.put("/models/{model_id}", status_code=status.HTTP_201_CREATED)
async def upload_model_file(
    model_id: uuid.UUID,
    request: Request,
    service: Annotated[ModelUploadService, Depends(get_upload_service)],
    authorization: Annotated[str | None, Header()] = None,
    content_length: Annotated[int | None, Header()] = None,
) -> UploadResult:
    """모델 파일을 받아 Data Storage에 넣고 검증 작업을 큐에 넣습니다. 본문은 파일 그대로입니다."""
    return await service.receive(
        model_id,
        extract_bearer_token(authorization),
        request.stream(),
        content_length=content_length,
    )
