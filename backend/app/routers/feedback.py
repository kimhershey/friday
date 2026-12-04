"""
@file feedback.py
@description router 계층(SVC-FB-02) — 답의 평가와 고친 답 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.feedback
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.feedback import (
    CollectedClearView,
    FeedbackBody,
    FeedbackList,
    FeedbackSettingsBody,
    FeedbackSettingsView,
    FeedbackView,
)
from backend.app.services.collected_record_service import CollectedRecordService
from backend.app.services.feedback_service import FeedbackService
from shared.domain.tools import RequestChannel

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}

router = APIRouter(
    tags=["feedback"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_feedback_service(request: Request) -> FeedbackService:
    """앱에 실린 피드백 서비스를 꺼냅니다."""
    service: FeedbackService = request.app.state.feedback_service
    return service


def get_collected_record_service(request: Request) -> CollectedRecordService:
    """앱에 실린, 모은 기록을 지우는 서비스를 꺼냅니다."""
    service: CollectedRecordService = request.app.state.collected_record_service
    return service


ServiceDependency = Annotated[FeedbackService, Depends(get_feedback_service)]
CollectedDependency = Annotated[CollectedRecordService, Depends(get_collected_record_service)]


@router.get("/feedback/settings")
async def get_feedback_settings(service: ServiceDependency) -> FeedbackSettingsView:
    """피드백을 모으는 중인지와 민감한 도구의 결과를 빼는지 내줍니다."""
    return await service.get_settings()


@router.put("/feedback/settings")
async def update_feedback_settings(
    service: ServiceDependency, body: FeedbackSettingsBody
) -> FeedbackSettingsView:
    """피드백을 모을지와 민감한 도구의 결과를 뺄지를 바꿉니다."""
    return await service.update_settings(body)


@router.delete("/feedback/collected")
async def clear_collected_records(service: CollectedDependency) -> CollectedClearView:
    """모은 기록(학습 표본, 평가와 고친 답, 입력의 전문)을 모두 지웁니다. 만든 묶음은 남습니다."""
    return await service.clear()


@router.get("/conversations/{conversation_id}/feedback")
async def list_conversation_feedback(
    conversation_id: uuid.UUID, service: ServiceDependency
) -> FeedbackList:
    """대화의 답마다 지금의 피드백을 내줍니다."""
    return await service.list_for_conversation(conversation_id)


@router.post("/messages/{message_id}/feedback", status_code=status.HTTP_201_CREATED)
async def leave_feedback(
    message_id: uuid.UUID, service: ServiceDependency, body: FeedbackBody
) -> FeedbackView:
    """답 하나에 평가나 고친 답을 남깁니다. 화면에서 사용자가 직접 남기는 길입니다."""
    return await service.leave(message_id, body, channel=RequestChannel.SCREEN)


@router.delete("/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_feedback(message_id: uuid.UUID, service: ServiceDependency) -> Response:
    """답 하나에 남긴 피드백을 거둡니다."""
    await service.withdraw(message_id, channel=RequestChannel.SCREEN)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
