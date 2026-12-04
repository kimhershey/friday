"""
@file test_postgres_admin.py
@description PostgreSQL에 계정과 데이터베이스를 만드는 어댑터를 실제 PostgreSQL로 확인합니다(DEP-INST-01).
@module deploy.tests.test_postgres_admin

테스트 DB의 계정이 관리자(superuser)일 때만 돕니다. 만든 계정과 데이터베이스는 끝나면 지웁니다.
"""

import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import asyncpg
import pytest
from pydantic import SecretStr

from deploy.postgres_admin import (
    DatabaseAdminError,
    DatabaseState,
    PostgresAdmin,
    PrepareOutcome,
)
from shared.config.settings import DatabaseSettings

pytestmark = pytest.mark.db

# 따옴표와 역슬래시가 든 암호도 SQL에 안전하게 들어가는지 봅니다.
_AWKWARD_PASSWORD = "p'w\"d\\x;--"


@dataclass(frozen=True)
class _Lab:
    """관리자 계정과, 테스트가 만들 계정의 이름."""

    admin: DatabaseSettings
    name: str

    def account(self, password: str = _AWKWARD_PASSWORD) -> DatabaseSettings:
        return DatabaseSettings(
            host=self.admin.host,
            port=self.admin.port,
            name=self.name,
            user=self.name,
            password=SecretStr(password),
            _env_file=None,
        )

    async def prepare(
        self, account: DatabaseSettings, *, reset_password: bool = False
    ) -> PrepareOutcome:
        return await PostgresAdmin().prepare(
            account,
            admin_user=self.admin.user,
            admin_password=self.admin.password.get_secret_value(),
            reset_password=reset_password,
        )


async def _connect_as_admin(admin: DatabaseSettings) -> Any:
    return await asyncpg.connect(
        host=admin.host,
        port=admin.port,
        user=admin.user,
        password=admin.password.get_secret_value(),
        database=admin.name,
    )


@pytest.fixture
async def lab(test_database_settings: DatabaseSettings) -> AsyncIterator[_Lab]:
    connection = await _connect_as_admin(test_database_settings)
    try:
        is_superuser = await connection.fetchval(
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
        )
        if not is_superuser:
            pytest.skip("테스트 DB의 계정이 관리자가 아닙니다")
        name = f"friday_install_{secrets.token_hex(4)}"
        yield _Lab(admin=test_database_settings, name=name)
        # 이름은 여기서 만든 영문과 숫자뿐입니다.
        await connection.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await connection.execute(f'DROP ROLE IF EXISTS "{name}"')
    finally:
        await connection.close()


async def test_account_and_database_are_created_once(lab: _Lab) -> None:
    admin = PostgresAdmin()
    account = lab.account()
    assert await admin.probe(account) is DatabaseState.LOGIN_FAILED

    first = await lab.prepare(account)
    second = await lab.prepare(account)

    assert (first.created_role, first.created_database) == (True, True)
    assert await admin.probe(account) is DatabaseState.READY
    assert await admin.applied_revisions(account) == []
    # 이미 있는 것은 그대로 둡니다.
    assert (second.created_role, second.created_database, second.changed_password) == (
        False,
        False,
        False,
    )


async def test_an_existing_account_keeps_its_password_unless_reset_is_allowed(lab: _Lab) -> None:
    admin = PostgresAdmin()
    await lab.prepare(lab.account())
    changed = lab.account("another-password")

    kept = await lab.prepare(changed)

    assert kept.password_mismatch
    assert await admin.probe(changed) is DatabaseState.LOGIN_FAILED

    reset = await lab.prepare(changed, reset_password=True)

    assert reset.changed_password
    assert await admin.probe(changed) is DatabaseState.READY


async def test_a_missing_database_is_told_apart_from_a_failed_login(lab: _Lab) -> None:
    await lab.prepare(lab.account())
    elsewhere = lab.account().model_copy(update={"name": f"{lab.name}_none"})

    assert await PostgresAdmin().probe(elsewhere) is DatabaseState.NO_DATABASE


async def test_a_wrong_admin_password_is_refused(lab: _Lab) -> None:
    with pytest.raises(DatabaseAdminError):
        await PostgresAdmin().prepare(
            lab.account(),
            admin_user=lab.admin.user,
            admin_password="wrong-password",
            reset_password=False,
        )


async def test_an_unreachable_server_is_reported(test_database_settings: DatabaseSettings) -> None:
    nowhere = test_database_settings.model_copy(update={"port": 1})

    assert await PostgresAdmin().probe(nowhere) is DatabaseState.NO_SERVER
