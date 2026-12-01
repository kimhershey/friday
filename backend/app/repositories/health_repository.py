"""
@file health_repository.py
@description repository 계층 — PostgreSQL이 응답하는지 확인합니다.
@module backend.app.repositories.health_repository
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


class HealthRepository:
    """DB 상태 점검에 쓰는 저장소."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def ping(self) -> None:
        """
        DB에 가장 가벼운 질의를 보냅니다.

        @raises Exception: 접속하지 못하거나 질의가 실패할 때
        """
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
