"""
@file engine.py
@description DB(CMN-DB-01) — PostgreSQL 접속과 세션을 만듭니다.
@module shared.db.engine
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from shared.config.settings import DatabaseSettings

SessionFactory = async_sessionmaker[AsyncSession]


def create_engine_from_url(url: URL | str, *, pool_size: int = 5) -> AsyncEngine:
    """
    접속 URL로 비동기 엔진을 만듭니다.

    @param url: SQLAlchemy 접속 URL
    @param pool_size: 접속 풀 크기
    @returns: 비동기 엔진
    """
    return create_async_engine(url, pool_size=pool_size, pool_pre_ping=True)


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    """
    DB 설정으로 비동기 엔진을 만듭니다.

    @param settings: 환경변수에서 읽은 DB 설정
    @returns: 비동기 엔진
    """
    return create_engine_from_url(settings.url, pool_size=settings.pool_size)


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    """
    엔진에 묶인 세션 공장을 만듭니다.

    @param engine: 비동기 엔진
    @returns: 세션 공장
    """
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope(session_factory: SessionFactory) -> AsyncIterator[AsyncSession]:
    """
    한 번의 작업 단위를 감싸는 세션. 끝나면 확정하고 오류가 나면 되돌립니다.

    @param session_factory: 세션 공장
    @returns: 작업 단위 동안 쓸 세션
    """
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
