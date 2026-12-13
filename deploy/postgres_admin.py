"""
@file postgres_admin.py
@description 설치(DEP-INST-01) — PostgreSQL에 프라이데이의 계정과 데이터베이스를 만드는 어댑터입니다.
@module deploy.postgres_admin

계정을 만드는 일은 PostgreSQL의 관리자 계정으로만 할 수 있습니다. 관리자의 암호는 설치하는 동안만
들고 있고, 파일과 로그에 남기지 않습니다(규칙 8). 이름과 암호는 PostgreSQL의 format()으로 따옴표를
입혀 SQL에 넣습니다.
"""

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

import asyncpg

from shared.config.settings import DatabaseSettings

_ADMIN_DATABASE = "postgres"
_CONNECT_TIMEOUT_SECONDS = 5.0
_ROLE_EXISTS = "SELECT 1 FROM pg_roles WHERE rolname = $1"
_IS_SUPERUSER = "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
_DATABASE_EXISTS = "SELECT 1 FROM pg_database WHERE datname = $1"
_CREATE_ROLE = "SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', $1::text, $2::text)"
_ALTER_ROLE = "SELECT format('ALTER ROLE %I LOGIN PASSWORD %L', $1::text, $2::text)"
_CREATE_DATABASE = "SELECT format('CREATE DATABASE %I OWNER %I', $1::text, $2::text)"
_REVISIONS = "SELECT version_num FROM alembic_version ORDER BY version_num"


class DatabaseState(StrEnum):
    """
    프라이데이의 계정으로 접속해 본 결과.

    오류 메시지가 한국어(lc_messages = Korean_Korea.949 등)인 Windows의 PostgreSQL은 접속을 거절할 때
    asyncpg가 읽을 수 있는 오류를 주지 못하고 연결만 끊깁니다. 그때는 계정이 없는지, 암호가 다른지,
    데이터베이스가 없는지 가릴 수 없으므로 LOGIN_FAILED로 봅니다.
    """

    READY = "ready"
    NO_SERVER = "no_server"  # PostgreSQL에 닿지 못함
    LOGIN_FAILED = "login_failed"  # 계정이 없거나 암호가 다름(또는 거절 이유를 알 수 없음)
    NO_DATABASE = "no_database"  # 계정은 맞지만 데이터베이스가 없음


class DatabaseAdminError(Exception):
    """관리자 계정으로 하려던 일이 되지 않았을 때의 오류."""


@dataclass(frozen=True)
class PrepareOutcome:
    """
    계정과 데이터베이스를 맞춘 결과.

    @param created_role: 계정을 새로 만들었는지
    @param changed_password: 있던 계정의 암호를 `.env`의 값으로 바꿨는지
    @param created_database: 데이터베이스를 새로 만들었는지
    @param password_mismatch: 계정이 이미 있는데 암호가 달라 그대로 둔 경우
    """

    created_role: bool = False
    changed_password: bool = False
    created_database: bool = False
    password_mismatch: bool = False


class DatabaseAdmin(Protocol):
    """설치 단계가 PostgreSQL에 시키는 일의 약속."""

    async def probe(self, account: DatabaseSettings) -> DatabaseState:
        """프라이데이의 계정으로 접속해 봅니다."""
        ...

    async def applied_revisions(self, account: DatabaseSettings) -> list[str]:
        """DB에 적용된 변경 이력의 끝들을 읽습니다."""
        ...

    async def prepare(
        self,
        account: DatabaseSettings,
        *,
        admin_user: str,
        admin_password: str,
        reset_password: bool,
    ) -> PrepareOutcome:
        """관리자 계정으로 프라이데이의 계정과 데이터베이스를 만듭니다."""
        ...


class PostgresAdmin:
    """asyncpg로 PostgreSQL에 직접 붙는 구현."""

    async def probe(self, account: DatabaseSettings) -> DatabaseState:
        """
        프라이데이의 계정으로 접속해 봅니다.

        @param account: `.env`에서 읽은 DB 설정
        @returns: 접속한 결과
        """
        try:
            connection = await self._connect(
                account,
                user=account.user,
                password=account.password.get_secret_value(),
                database=account.name,
            )
        except asyncpg.InvalidCatalogNameError:
            return DatabaseState.NO_DATABASE
        except (
            asyncpg.InvalidPasswordError,
            asyncpg.InvalidAuthorizationSpecificationError,
            asyncpg.ConnectionDoesNotExistError,  # 서버가 받아 놓고 끊음: 거절당한 것
        ):
            return DatabaseState.LOGIN_FAILED
        except (OSError, TimeoutError, asyncpg.PostgresError):
            return DatabaseState.NO_SERVER
        await connection.close()
        return DatabaseState.READY

    async def applied_revisions(self, account: DatabaseSettings) -> list[str]:
        """
        DB에 적용된 변경 이력의 끝들을 읽습니다.

        @param account: `.env`에서 읽은 DB 설정
        @returns: 이력 번호. 적용한 적이 없으면 빈 목록
        """
        connection = await self._connect(
            account,
            user=account.user,
            password=account.password.get_secret_value(),
            database=account.name,
        )
        try:
            rows = await connection.fetch(_REVISIONS)
        except asyncpg.UndefinedTableError:
            return []
        finally:
            await connection.close()
        return [str(row["version_num"]) for row in rows]

    async def prepare(
        self,
        account: DatabaseSettings,
        *,
        admin_user: str,
        admin_password: str,
        reset_password: bool,
    ) -> PrepareOutcome:
        """
        관리자 계정으로 프라이데이의 계정과 데이터베이스를 만듭니다. 이미 있는 것은 그대로 둡니다.

        @param account: 만들 계정과 데이터베이스(`.env`의 값)
        @param admin_user: PostgreSQL 관리자 계정의 이름
        @param admin_password: 관리자 계정의 암호
        @param reset_password: 계정이 이미 있을 때 암호를 `.env`의 값으로 바꿀지
        @returns: 무엇을 만들었는지
        @raises DatabaseAdminError: 관리자 계정으로 접속하지 못했거나 권한이 모자랄 때
        """
        try:
            connection = await self._connect(
                account, user=admin_user, password=admin_password, database=_ADMIN_DATABASE
            )
        except (
            asyncpg.InvalidPasswordError,
            asyncpg.InvalidAuthorizationSpecificationError,
            asyncpg.ConnectionDoesNotExistError,  # 서버가 받아 놓고 끊음: 거절당한 것
        ) as error:
            raise DatabaseAdminError(
                f"관리자 계정({admin_user})으로 접속하지 못했습니다. 암호를 확인하세요."
            ) from error
        except (OSError, TimeoutError, asyncpg.PostgresError) as error:
            raise DatabaseAdminError("PostgreSQL에 닿지 못했습니다.") from error

        try:
            if not await connection.fetchval(_IS_SUPERUSER):
                raise DatabaseAdminError(
                    f"{admin_user} 계정은 PostgreSQL의 관리자(superuser)가 아닙니다."
                )
            return await self._prepare(connection, account, reset_password=reset_password)
        except asyncpg.PostgresError as error:
            raise DatabaseAdminError(f"PostgreSQL이 거절했습니다: {error}") from error
        finally:
            await connection.close()

    async def _prepare(
        self, connection: Any, account: DatabaseSettings, *, reset_password: bool
    ) -> PrepareOutcome:
        """계정, 데이터베이스, 암호를 차례로 맞춥니다."""
        password = account.password.get_secret_value()
        changed_password = False
        password_mismatch = False

        # 1) 계정
        created_role = False
        role_exists = await connection.fetchval(_ROLE_EXISTS, account.user) is not None
        if not role_exists:
            await connection.execute(
                await connection.fetchval(_CREATE_ROLE, account.user, password)
            )
            created_role = True

        # 2) 데이터베이스
        created_database = False
        database_exists = await connection.fetchval(_DATABASE_EXISTS, account.name) is not None
        if not database_exists:
            await connection.execute(
                await connection.fetchval(_CREATE_DATABASE, account.name, account.user)
            )
            created_database = True

        # 3) 있던 계정의 암호. 데이터베이스가 생긴 뒤에 접속해 봐야, 거절된 까닭이 암호뿐입니다.
        #    허락받았을 때만 암호를 .env의 값으로 바꿉니다.
        if role_exists and await self.probe(account) is DatabaseState.LOGIN_FAILED:
            if reset_password:
                await connection.execute(
                    await connection.fetchval(_ALTER_ROLE, account.user, password)
                )
                changed_password = True
            else:
                password_mismatch = True

        return PrepareOutcome(
            created_role=created_role,
            changed_password=changed_password,
            created_database=created_database,
            password_mismatch=password_mismatch,
        )

    @staticmethod
    async def _connect(
        account: DatabaseSettings, *, user: str, password: str, database: str
    ) -> Any:
        """이 PC의 PostgreSQL에 접속합니다. 닿지 않으면 오래 기다리지 않습니다."""
        async with asyncio.timeout(_CONNECT_TIMEOUT_SECONDS):
            return await asyncpg.connect(
                host=account.host,
                port=account.port,
                user=user,
                password=password,
                database=database,
            )
