"""
@file models.py
@description router 계층(SVC-MODEL-01) — 모델 등록부와 자리 배정 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.models

가져오기는 작업을 등록하고 바로 답합니다. 진행은 모델 목록의 진행 값으로 읽습니다.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.model_evals import EvalBoardView
from backend.app.schemas.models import (
    DeploymentList,
    ImportFromUrlBody,
    ModelList,
    ModelView,
    ProfileLinkBody,
    ProfileList,
    SlotAssignmentsBody,
    SlotBoard,
    UploadRequestBody,
    UploadTicketView,
)
from backend.app.services.model_eval_service import ModelEvalService
from backend.app.services.model_service import ModelService
from backend.app.services.model_upload_service import ModelUploadService
from backend.app.services.slot_service import SlotService
from shared.domain.operating_mode import OperatingMode

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/models",
    tags=["models"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_model_service(request: Request) -> ModelService:
    """앱에 실린 모델 등록부 서비스를 꺼냅니다."""
    service: ModelService = request.app.state.model_service
    return service


def get_slot_service(request: Request) -> SlotService:
    """앱에 실린 자리와 배치 서비스를 꺼냅니다."""
    service: SlotService = request.app.state.slot_service
    return service


def get_eval_service(request: Request) -> ModelEvalService:
    """앱에 실린 학습 결과물의 평가와 교체 서비스를 꺼냅니다."""
    service: ModelEvalService = request.app.state.model_eval_service
    return service


def get_upload_service(request: Request) -> ModelUploadService:
    """앱에 실린 모델 파일 올리기 서비스를 꺼냅니다."""
    service: ModelUploadService = request.app.state.model_upload_service
    return service


ModelServiceDependency = Annotated[ModelService, Depends(get_model_service)]
SlotServiceDependency = Annotated[SlotService, Depends(get_slot_service)]
UploadServiceDependency = Annotated[ModelUploadService, Depends(get_upload_service)]
EvalServiceDependency = Annotated[ModelEvalService, Depends(get_eval_service)]


# ── 모델 등록부 ──────────────────────────────────────────
# 고정된 경로를 `/{model_id}`보다 먼저 둡니다.


@router.get("")
async def list_models(service: ModelServiceDependency) -> ModelList:
    """등록부의 모델을 새로 등록한 것부터 내줍니다."""
    return await service.list_models()


@router.get("/profiles")
async def list_profiles(service: ModelServiceDependency) -> ProfileList:
    """모델에 연결할 수 있는 프로필의 이름을 내줍니다."""
    return service.list_profiles()


@router.post("/imports", status_code=status.HTTP_202_ACCEPTED)
async def import_from_url(body: ImportFromUrlBody, service: ModelServiceDependency) -> ModelView:
    """주소에서 모델을 가져오는 작업을 등록합니다."""
    return await service.import_from_url(body)


@router.post("/uploads", status_code=status.HTTP_201_CREATED)
async def open_upload(
    body: UploadRequestBody, service: UploadServiceDependency
) -> UploadTicketView:
    """이 PC의 파일을 올릴 모델을 등록하고, 한 번 쓰는 올리기 표를 내줍니다(IF-10)."""
    return await service.open_upload(body)


# ── 자리 배정 ───────────────────────────────────────────


@router.get("/slots/{mode}")
async def read_slots(mode: OperatingMode, service: SlotServiceDependency) -> SlotBoard:
    """운영 모드의 저장된 자리 배정과 GPU 메모리 셈을 내줍니다."""
    return await service.get_board(mode)


@router.post("/slots/{mode}/check")
async def check_slots(
    mode: OperatingMode, body: SlotAssignmentsBody, service: SlotServiceDependency
) -> SlotBoard:
    """고친 조합을 저장하지 않고 셈만 해 봅니다."""
    return await service.check(mode, body)


@router.put("/slots/{mode}")
async def save_slots(
    mode: OperatingMode, body: SlotAssignmentsBody, service: SlotServiceDependency
) -> SlotBoard:
    """자리 배정 묶음을 저장합니다. 예산을 넘으면 저장하지 않고 넘는 양을 알립니다."""
    return await service.save(mode, body)


@router.get("/deployments")
async def list_deployments(
    service: SlotServiceDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DeploymentList:
    """배치 기록을 새것부터 내줍니다."""
    return await service.list_deployments(limit)


# ── 학습 결과물의 평가와 교체 ──────────────────────────────


@router.get("/evals")
async def read_evals(service: EvalServiceDependency) -> EvalBoardView:
    """지금 모델, 가져온 학습 결과물, 그 평가와 교체 판정을 내줍니다."""
    return await service.get_board()


@router.post("/evals/rollback")
async def rollback_chat_model(service: EvalServiceDependency) -> EvalBoardView:
    """대화 모델을 가장 나중에 바꾸기 전의 것으로 되돌립니다."""
    return await service.rollback()


@router.post("/{model_id}/evals", status_code=status.HTTP_202_ACCEPTED)
async def request_eval(model_id: uuid.UUID, service: EvalServiceDependency) -> EvalBoardView:
    """모델을 평가하는 작업을 등록합니다."""
    return await service.request(model_id)


@router.post("/{model_id}/evals/cancel")
async def cancel_eval(model_id: uuid.UUID, service: EvalServiceDependency) -> EvalBoardView:
    """모델의 평가를 멈춥니다."""
    return await service.cancel(model_id)


@router.post("/{model_id}/replace")
async def replace_chat_model(model_id: uuid.UUID, service: EvalServiceDependency) -> EvalBoardView:
    """지금 대화에 쓰는 모델을 이 모델로 바꿉니다. 교체 조건을 만족할 때만 바꿉니다."""
    return await service.replace(model_id)


# ── 모델 하나 ───────────────────────────────────────────


@router.get("/{model_id}")
async def read_model(model_id: uuid.UUID, service: ModelServiceDependency) -> ModelView:
    """모델 하나를 내줍니다."""
    return await service.get_model(model_id)


@router.put("/{model_id}/profile")
async def link_profile(
    model_id: uuid.UUID, body: ProfileLinkBody, service: ModelServiceDependency
) -> ModelView:
    """모델에 프로필을 연결합니다."""
    return await service.link_profile(model_id, body.profile_id)


@router.post("/{model_id}/import/cancel")
async def cancel_import(model_id: uuid.UUID, service: ModelServiceDependency) -> ModelView:
    """가져오기를 멈춥니다."""
    return await service.cancel_import(model_id)


@router.post("/{model_id}/archive")
async def archive_model(model_id: uuid.UUID, service: ModelServiceDependency) -> ModelView:
    """모델을 보관으로 돌립니다."""
    return await service.archive(model_id)


@router.post("/{model_id}/restore")
async def restore_model(model_id: uuid.UUID, service: ModelServiceDependency) -> ModelView:
    """보관한 모델을 다시 사용 가능으로 돌립니다."""
    return await service.restore(model_id)


@router.delete("/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model(model_id: uuid.UUID, service: ModelServiceDependency) -> Response:
    """모델을 등록부와 Data Storage에서 지웁니다."""
    await service.delete_model(model_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
