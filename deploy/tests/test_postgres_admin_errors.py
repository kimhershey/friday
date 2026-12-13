"""
@file test_postgres_admin_errors.py
@description 접속 오류를 어떤 상태로 보는지 확인합니다(DEP-INST-01). 실제 PostgreSQL 없이 돕니다.
@module deploy.tests.test_postgres_admin_errors

오류 메시지가 한국어인 Windows의 PostgreSQL은 로그인을 거절할 때 연결만 끊습니다. 이것을 "서버에
닿지 못함"으로 보면 설치가 계정을 만드는 단계로 넘어가지 못합니다.
"""

from typing import Any

import asyncpg
import pytest
from pydantic import SecretStr

from deploy.postgres_admin import DatabaseAdminError, DatabaseState, PostgresAdmin
from shared.config.settings import DatabaseSettings


def _account() -> DatabaseSettings:
    return DatabaseSettings(
        host="127.0.0.1",
        port=5432,
        name="friday",
        user="friday",
        password=SecretStr("pw"),
        _env_file=None,
    )


def _failing_connect(error: BaseException) -> Any:
    async def connect(**_: Any) -> Any:
        raise error

    return connect


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (asyncpg.ConnectionDoesNotExistError("connection was closed"), DatabaseState.LOGIN_FAILED),
        (asyncpg.InvalidPasswordError("bad"), DatabaseState.LOGIN_FAILED),
        (ConnectionRefusedError("refused"), DatabaseState.NO_SERVER),
        (TimeoutError(), DatabaseState.NO_SERVER),
    ],
)
async def test_a_dropped_connection_is_a_refusal_not_a_missing_server(
    monkeypatch: pytest.MonkeyPatch, error: BaseException, state: DatabaseState
) -> None:
    monkeypatch.setattr(asyncpg, "connect", _failing_connect(error))

    assert await PostgresAdmin().probe(_account()) is state


async def test_a_dropped_admin_connection_asks_for_the_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        asyncpg,
        "connect",
        _failing_connect(asyncpg.ConnectionDoesNotExistError("connection was closed")),
    )

    with pytest.raises(DatabaseAdminError, match="암호를 확인하세요"):
        await PostgresAdmin().prepare(
            _account(), admin_user="postgres", admin_password="x", reset_password=False
        )
