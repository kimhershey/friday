"""
@file tools.py
@description router 계층(SVC-TOOL-01) — 등록된 도구의 목록 API입니다. 읽기만 있고, 웹 서버(IF-02)만 부를 수 있습니다.
@module backend.app.routers.tools
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from backend.app.core.security import require_web_service_token
from backend.app.schemas.errors import ErrorResponse
from backend.app.schemas.tools import ToolList
from backend.app.services.tool_registry import ToolRegistry

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {401: {"model": ErrorResponse}}

router = APIRouter(
    prefix="/tools",
    tags=["tools"],
    dependencies=[Depends(require_web_service_token)],
    responses=_ERROR_RESPONSES,
)


def get_tool_registry(request: Request) -> ToolRegistry:
    """앱에 실린 도구 등록부를 꺼냅니다."""
    registry: ToolRegistry = request.app.state.tool_registry
    return registry


RegistryDependency = Annotated[ToolRegistry, Depends(get_tool_registry)]


@router.get("")
async def list_tools(registry: RegistryDependency) -> ToolList:
    """등록된 내장 도구를 등록한 순서대로 내줍니다. 도구 창이 묶음별 기본 등급을 보이는 데 씁니다."""
    return registry.catalog()
