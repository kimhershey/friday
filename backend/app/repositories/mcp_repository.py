"""
@file mcp_repository.py
@description repository 계층 — MCP 서버 등록부. mcp_servers, mcp_tools에 닿는 코드는 여기에만 둡니다.
@module backend.app.repositories.mcp_repository
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.tools import McpServerRow, McpToolRow


class McpRepository:
    """MCP 서버와 도구 정의의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ── 서버 ─────────────────────────────────────────────

    async def add_server(self, row: McpServerRow) -> McpServerRow:
        """서버 하나를 등록부에 넣습니다."""
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def get_server(self, server_id: uuid.UUID) -> McpServerRow | None:
        """번호로 서버를 찾습니다."""
        return await self._session.get(McpServerRow, server_id)

    async def find_server_by_name(self, name: str) -> McpServerRow | None:
        """이름으로 서버를 찾습니다."""
        result = await self._session.execute(select(McpServerRow).where(McpServerRow.name == name))
        return result.scalar_one_or_none()

    async def list_servers(self) -> Sequence[McpServerRow]:
        """모든 서버를 이름 순서로 내줍니다."""
        result = await self._session.execute(select(McpServerRow).order_by(McpServerRow.name))
        return result.scalars().all()

    async def update_server(self, server_id: uuid.UUID, **fields: Any) -> None:
        """서버의 열 몇 개를 고칩니다."""
        await self._session.execute(
            update(McpServerRow).where(McpServerRow.id == server_id).values(**fields)
        )

    async def delete_server(self, server_id: uuid.UUID) -> bool:
        """
        서버를 지웁니다. 그 서버의 도구 정의도 함께 지워집니다.

        @returns 지운 것이 있으면 True
        """
        result = await self._session.execute(
            delete(McpServerRow).where(McpServerRow.id == server_id).returning(McpServerRow.id)
        )
        return result.scalar_one_or_none() is not None

    # ── 도구 ─────────────────────────────────────────────

    async def list_tools(self, server_id: uuid.UUID) -> Sequence[McpToolRow]:
        """서버의 도구를 이름 순서로 내줍니다."""
        result = await self._session.execute(
            select(McpToolRow).where(McpToolRow.server_id == server_id).order_by(McpToolRow.name)
        )
        return result.scalars().all()

    async def list_all_tools(self) -> Sequence[McpToolRow]:
        """모든 서버의 도구를 내줍니다."""
        result = await self._session.execute(
            select(McpToolRow).order_by(McpToolRow.server_id, McpToolRow.name)
        )
        return result.scalars().all()

    async def get_tool(self, server_id: uuid.UUID, name: str) -> McpToolRow | None:
        """서버의 도구 하나를 이름으로 찾습니다."""
        result = await self._session.execute(
            select(McpToolRow).where(McpToolRow.server_id == server_id, McpToolRow.name == name)
        )
        return result.scalar_one_or_none()

    async def add_tool(self, row: McpToolRow) -> None:
        """도구 정의 하나를 넣습니다."""
        self._session.add(row)
        await self._session.flush()

    async def update_tool(self, tool_id: uuid.UUID, **fields: Any) -> None:
        """도구의 열 몇 개를 고칩니다."""
        await self._session.execute(
            update(McpToolRow).where(McpToolRow.id == tool_id).values(**fields)
        )

    async def delete_tools(self, tool_ids: Sequence[uuid.UUID]) -> None:
        """도구 정의 여러 개를 지웁니다(서버가 더는 알려 주지 않는 도구)."""
        if not tool_ids:
            return
        await self._session.execute(delete(McpToolRow).where(McpToolRow.id.in_(tool_ids)))
