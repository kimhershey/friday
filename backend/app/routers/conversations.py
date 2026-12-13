"""
@file conversations.py
@description router 계층(SVC-CONV-01) — 대화 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.conversations

답은 생성되는 대로 사건 스트림(text/event-stream)으로 보냅니다. 받는 쪽이 연결을 끊으면
생성도 멈춥니다.
"""

import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from backend.app.core.security import require_web_service_token
from backend.app.schemas.conversations import (
    ConversationList,
    ConversationSummary,
    ConversationUpdateBody,
    MessageList,
    TurnRequestBody,
    TurnStreamEvent,
)
from backend.app.schemas.errors import ErrorResponse
from backend.app.services.conversation_service import ConversationService
from backend.app.services.typed_answer_voice_service import TypedAnswerVoiceService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/conversations",
    tags=["conversations"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_conversation_service(request: Request) -> ConversationService:
    """앱에 실린 대화 서비스를 꺼냅니다."""
    service: ConversationService = request.app.state.conversation_service
    return service


def get_typed_answer_voice_service(request: Request) -> TypedAnswerVoiceService:
    """앱에 실린, 글로 물은 답을 읽는 서비스를 꺼냅니다."""
    service: TypedAnswerVoiceService = request.app.state.typed_answer_voice_service
    return service


ServiceDependency = Annotated[ConversationService, Depends(get_conversation_service)]
ReaderDependency = Annotated[TypedAnswerVoiceService, Depends(get_typed_answer_voice_service)]


async def _encode_events(events: AsyncGenerator[TurnStreamEvent]) -> AsyncIterator[bytes]:
    """사건을 사건 스트림의 글로 바꿉니다. 연결이 끊기면 사건을 만드는 쪽도 닫습니다."""
    async with aclosing(events) as stream:
        async for event in stream:
            yield f"event: {event.type}\ndata: {event.model_dump_json()}\n\n".encode()


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_conversation(service: ServiceDependency) -> ConversationSummary:
    """빈 대화를 만듭니다."""
    return await service.create_conversation()


@router.get("")
async def list_conversations(
    service: ServiceDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ConversationList:
    """대화를 최근에 쓴 것부터 내줍니다."""
    return await service.list_conversations(limit=limit, offset=offset)


@router.get("/{conversation_id}/messages")
async def read_messages(conversation_id: uuid.UUID, service: ServiceDependency) -> MessageList:
    """대화의 메시지를 내줍니다."""
    return await service.get_messages(conversation_id)


@router.patch("/{conversation_id}")
async def update_conversation(
    conversation_id: uuid.UUID, service: ServiceDependency, body: ConversationUpdateBody
) -> ConversationSummary:
    """대화를 기록하지 않는 대화로 정하거나 되돌립니다."""
    return await service.set_recorded(conversation_id, recorded=body.recorded)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: uuid.UUID, service: ServiceDependency) -> Response:
    """대화를 지웁니다."""
    await service.delete_conversation(conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{conversation_id}/turns",
    response_class=StreamingResponse,
    responses={503: {"model": ErrorResponse}},
)
async def run_turn(
    conversation_id: uuid.UUID,
    body: TurnRequestBody,
    service: ServiceDependency,
    reader: ReaderDependency,
) -> StreamingResponse:
    """
    사용자의 말을 받아 답을 사건 스트림으로 보냅니다.

    대화, 자리, 추론 서버에 문제가 있으면 스트림을 열기 전에 오류로 답합니다.
    설정을 켜 두었으면 답을 소리 내어 읽기도 합니다(VR-20).
    """
    turn = await service.prepare_turn(conversation_id, body)
    return StreamingResponse(
        _encode_events(
            reader.read_aloud(
                service.run_turn(turn),
                question=turn.request_text,
                summarizer=turn.runtime.spoken_summarizer,
            )
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
