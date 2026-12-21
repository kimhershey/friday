"""
@file conftest.py
@description 테스트 공용 준비물 — PostgreSQL이 필요한 테스트에 깨끗한 DB를 내줍니다.
@module conftest

FRIDAY_TEST_DATABASE_URL이 없으면 db 표시가 붙은 테스트는 건너뜁니다.
예: postgresql+asyncpg://friday_test:<비밀번호>@127.0.0.1:5432/friday_test
"""

import asyncio
import os
from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from shared.config.settings import DatabaseSettings
from shared.db.migrate import upgrade_all

_TEST_DATABASE_URL_VARIABLE = "FRIDAY_TEST_DATABASE_URL"


async def _reset_schema(database_url: str) -> None:
    """테스트 DB의 public 스키마를 비웁니다."""
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def database_url() -> str:
    """
    테스트 DB의 접속 URL. 환경변수가 없으면 테스트를 건너뜁니다.

    @returns: 접속 URL
    """
    url = os.environ.get(_TEST_DATABASE_URL_VARIABLE)
    if not url:
        pytest.skip(f"{_TEST_DATABASE_URL_VARIABLE}이 없어 DB 테스트를 건너뜁니다")
    return url


@pytest.fixture(scope="session")
def migrated_database_url(database_url: str) -> str:
    """
    스키마를 비우고 모든 테이블 묶음의 변경 이력을 적용한 테스트 DB.

    @param database_url: 테스트 DB의 접속 URL
    @returns: 같은 접속 URL
    """
    asyncio.run(_reset_schema(database_url))
    upgrade_all(database_url)
    return database_url


@pytest.fixture
async def db_engine(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    """
    변경 이력이 적용된 테스트 DB의 엔진.

    @param migrated_database_url: 준비된 테스트 DB의 접속 URL
    @returns: 테스트가 끝나면 닫히는 엔진
    """
    engine = create_async_engine(migrated_database_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
def test_database_settings(migrated_database_url: str) -> DatabaseSettings:
    """
    테스트 DB의 접속 정보를 DB 설정의 꼴로 풉니다. pg_dump처럼 접속 정보를 따로 받는 프로그램에 넘길 때 씁니다.

    @param migrated_database_url: 준비된 테스트 DB의 접속 URL
    @returns: 같은 DB를 가리키는 설정
    """
    parsed = make_url(migrated_database_url)
    return DatabaseSettings(
        host=parsed.host or "127.0.0.1",
        port=parsed.port or 5432,
        name=parsed.database or "",
        user=parsed.username or "",
        password=SecretStr(parsed.password or ""),
        _env_file=None,
    )


@pytest.fixture(autouse=True)
def _windows_voice_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    테스트가 운영체제와 상관없이 같게 돌도록, CosyVoice 대신 Windows 음성으로 말하기를 꺼 둡니다.

    Windows 음성을 다루는 테스트는 설정에 `windows_voice=True`를 직접 넘겨 켭니다.
    내장 음성도 같은 까닭으로 꺼 둡니다. 개발하는 PC에 모델을 받아 두었는지에 따라 결과가 달라지지 않게
    하려는 것이고, 내장 음성을 다루는 테스트는 `builtin_voice=True`를 직접 넘겨 켭니다.
    """
    monkeypatch.setenv("FRIDAY_TTS_WINDOWS_VOICE", "false")
    monkeypatch.setenv("FRIDAY_TTS_BUILTIN_VOICE", "false")
