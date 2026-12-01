"""
@file env.py
@description DB(CMN-DB-03) — Alembic이 변경 이력을 적용할 때 부르는 진입점입니다.
@module shared.db.migrations.env
"""

import asyncio

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from shared.db.base import Base
from shared.db.bundles import import_all_tables

# 등록된 묶음의 테이블을 모두 불러와야 자동 비교(autogenerate)가 동작합니다.
import_all_tables()
target_metadata = Base.metadata


def _run_with_connection(connection: Connection) -> None:
    """이미 열린 접속 위에서 변경 이력을 적용합니다."""
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    """접속을 열고 변경 이력을 적용합니다. 접속 URL은 실행기가 넘겨준 값을 씁니다."""
    database_url = context.config.attributes["database_url"]
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run_with_connection)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("오프라인 모드는 지원하지 않습니다. DB에 접속해 적용하세요.")

asyncio.run(_run_online())
