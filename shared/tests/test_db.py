"""
@file test_db.py
@description 변경 이력과 설정 저장소를 실제 PostgreSQL에서 확인합니다(CMN-DB).
@module shared.tests.test_db
"""

import asyncio

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from shared.db.base import Base
from shared.db.bundles import TABLE_BUNDLES, get_bundle, import_all_tables
from shared.db.engine import create_session_factory, session_scope
from shared.db.migrate import downgrade_bundle, upgrade_all
from shared.db.repositories.settings_repository import SettingsRepository

pytestmark = pytest.mark.db


def test_every_bundle_has_migrations() -> None:
    for bundle in TABLE_BUNDLES:
        assert list(bundle.versions_dir.glob("*.py")), f"변경 이력이 없는 묶음: {bundle.name}"

    with pytest.raises(KeyError):
        get_bundle("없는-묶음")


async def test_migrations_create_registered_tables(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        table_names = await connection.run_sync(lambda sync: inspect(sync).get_table_names())
        heads = (await connection.execute(text("SELECT version_num FROM alembic_version"))).all()

    expected = {"settings", "conversations", "messages", "turn_traces", "models", "slots", "jobs"}
    assert expected <= set(table_names)
    # 묶음마다 가지가 하나씩 있으므로 적용된 끝도 묶음 수만큼입니다.
    assert len(heads) == len(TABLE_BUNDLES)


async def test_migrations_match_table_definitions(db_engine: AsyncEngine) -> None:
    """변경 이력을 다 적용한 DB가 테이블 정의와 같은지 봅니다(이력을 빠뜨리면 여기서 걸립니다)."""
    import_all_tables()

    def differences(connection: Connection) -> list[object]:
        context = MigrationContext.configure(connection)
        return list(compare_metadata(context, Base.metadata))

    async with db_engine.connect() as connection:
        found = await connection.run_sync(differences)

    assert found == []


async def test_bundle_can_be_rolled_back_alone(db_engine: AsyncEngine, database_url: str) -> None:
    """묶음 하나만 되돌려도 다른 묶음의 테이블은 남습니다(PRE-07)."""
    await asyncio.to_thread(downgrade_bundle, database_url, "jobs")
    try:
        async with db_engine.connect() as connection:
            table_names = await connection.run_sync(lambda sync: inspect(sync).get_table_names())
    finally:
        # 뒤의 테스트가 쓰도록 되돌린 묶음을 다시 올립니다.
        await asyncio.to_thread(upgrade_all, database_url)

    assert "jobs" not in table_names
    assert {"settings", "conversations", "models"} <= set(table_names)


async def test_settings_repository_crud(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)

    async with session_scope(session_factory) as session:
        repository = SettingsRepository(session)
        await repository.set("ui.theme", "dark-orange")
        await repository.set("ui.shortcuts", {"call": "Ctrl+Alt+F"})
        await repository.set("voice.wait_seconds", 90)
        await repository.set("ui.theme", "light-blue")

    async with session_scope(session_factory) as session:
        repository = SettingsRepository(session)
        assert await repository.get("ui.theme") == "light-blue"
        assert await repository.get("없는.키") is None
        assert await repository.get_by_prefix("ui.") == {
            "ui.shortcuts": {"call": "Ctrl+Alt+F"},
            "ui.theme": "light-blue",
        }
        assert await repository.delete("ui.theme") is True
        assert await repository.delete("ui.theme") is False


async def test_session_scope_rolls_back_on_error(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)

    with pytest.raises(RuntimeError):
        async with session_scope(session_factory) as session:
            await SettingsRepository(session).set("rollback.key", 1)
            raise RuntimeError("되돌리기 확인")

    async with session_scope(session_factory) as session:
        assert await SettingsRepository(session).get("rollback.key") is None
