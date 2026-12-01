"""
@file memories.py
@description router 계층(SVC-MEM-01) — 장기 기억 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.memories
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.memories import (
    MemoryCreateBody,
    MemoryList,
    MemorySettingsBody,
    MemorySettingsView,
    MemoryUpdateBody,
    MemoryView,
)
from backend.app.services.memory_service import MemoryService
from shared.domain.memories import MAX_MEMORY_CHARACTERS, MemoryTrust

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/memories",
    tags=["memories"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_memory_service(request: Request) -> MemoryService:
    """앱에 실린 기억 서비스를 꺼냅니다."""
    service: MemoryService = request.app.state.memory_service
    return service


ServiceDependency = Annotated[MemoryService, Depends(get_memory_service)]


@router.get("")
async def list_memories(
    service: ServiceDependency,
    trust: MemoryTrust | None = None,
    q: Annotated[str | None, Query(max_length=MAX_MEMORY_CHARACTERS)] = None,
) -> MemoryList:
    """기억을 새로 넣은 것부터 내줍니다. 신뢰 구분과 찾는 말로 거를 수 있습니다."""
    query = q.strip() if q is not None else None
    return await service.list_memories(trust=trust, query=query or None)


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_memory(service: ServiceDependency, body: MemoryCreateBody) -> MemoryView:
    """사용자가 직접 적은 기억을 넣습니다."""
    return await service.add_memory(body)


@router.get("/settings")
async def get_memory_settings(service: ServiceDependency) -> MemorySettingsView:
    """자동으로 기억하기와 대답에 쓰기가 켜져 있는지 내줍니다."""
    return await service.get_settings()


@router.put("/settings")
async def update_memory_settings(
    service: ServiceDependency, body: MemorySettingsBody
) -> MemorySettingsView:
    """기억 설정에서 적은 항목만 바꿉니다."""
    return await service.update_settings(body)


@router.patch("/{memory_id}")
async def update_memory(
    service: ServiceDependency, memory_id: uuid.UUID, body: MemoryUpdateBody
) -> MemoryView:
    """기억의 글을 고치거나, 확인을 기다리던 기억을 쓰기로 합니다."""
    return await service.update_memory(memory_id, body)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(service: ServiceDependency, memory_id: uuid.UUID) -> Response:
    """기억 한 건을 지웁니다."""
    await service.delete_memory(memory_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
