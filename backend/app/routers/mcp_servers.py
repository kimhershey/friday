"""
@file mcp_servers.py
@description router 계층(EX-03) — MCP 서버 등록부 API의 진입점입니다. 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.mcp_servers

서버를 더하고 검토하는 길은 화면의 도구 창뿐입니다. 모델이 부르는 도구에는 이 기능이 없어 음성으로는 더할 수 없습니다.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.mcp import (
    McpServerCreate,
    McpServerList,
    McpServerPatch,
    McpServerReview,
    McpServerView,
)
from backend.app.services.mcp_server_service import McpServerService

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}

router = APIRouter(
    prefix="/mcp/servers",
    tags=["mcp"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_mcp_server_service(request: Request) -> McpServerService:
    """앱에 실린 MCP 서버 등록부 서비스를 꺼냅니다."""
    service: McpServerService = request.app.state.mcp_server_service
    return service


ServiceDependency = Annotated[McpServerService, Depends(get_mcp_server_service)]


@router.get("")
async def list_servers(service: ServiceDependency) -> McpServerList:
    """등록한 서버와 그 도구(설명 전문, 입력 형식, 검토 결과)를 이름 순서로 내줍니다."""
    return await service.list_servers()


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_server(service: ServiceDependency, body: McpServerCreate) -> McpServerView:
    """서버를 등록하고, 띄워서 정보와 도구 목록을 조회합니다. 도구는 검토하기 전까지 쓰지 않습니다."""
    return await service.add_server(body)


@router.post("/{server_id}/inspect")
async def inspect_server(service: ServiceDependency, server_id: uuid.UUID) -> McpServerView:
    """서버의 정보와 도구 목록을 다시 조회합니다. 승인한 정의가 바뀐 도구는 막습니다."""
    return await service.inspect(server_id)


@router.put("/{server_id}/review")
async def review_server(
    service: ServiceDependency, server_id: uuid.UUID, body: McpServerReview
) -> McpServerView:
    """도구마다 쓸지와 등급을 정하고, 검토하며 본 정의를 고정합니다."""
    return await service.review(server_id, body)


@router.patch("/{server_id}")
async def update_server(
    service: ServiceDependency, server_id: uuid.UUID, body: McpServerPatch
) -> McpServerView:
    """서버를 켜거나 끄고, PC 밖 통신 표시를 바꿉니다."""
    return await service.update(server_id, body)


@router.delete("/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_server(service: ServiceDependency, server_id: uuid.UUID) -> Response:
    """서버를 등록부에서 지우고 프로세스를 내립니다."""
    await service.remove(server_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
