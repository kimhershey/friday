"""
@file postgres_dumper.py
@description 백업(CMN-BAK-01) — PostgreSQL의 pg_dump와 pg_restore를 부르는 어댑터입니다(NF-19).
@module shared.backup.postgres_dumper

이 두 프로그램은 여기서만 부릅니다(규칙 7). 비밀번호는 명령줄에 적지 않고 자식 프로세스의 환경변수로만
넘겨, 프로세스 목록과 로그에 남지 않게 합니다(규칙 8).

두 프로그램은 DB 서버와 같은 판(주 번호)이어야 합니다. 서버보다 새 판의 pg_restore는 서버가 모르는
설정을 보내 되살리기가 실패하고, 서버보다 새 판의 pg_dump로 뜬 파일은 서버와 같은 판의 pg_restore가
읽지 못할 수 있습니다. 그래서 부르기 전에 판을 견주고, 다르면 하지 않습니다.
"""

import asyncio
import logging
import os
import re
from collections.abc import Sequence
from pathlib import Path

import asyncpg

from shared.config.settings import DatabaseSettings
from shared.ports.database_dump import DatabaseDumpError

logger = logging.getLogger(__name__)

# pg_dump가 비밀번호를 읽는 환경변수의 이름입니다. 값이 아닙니다.
_PASSWORD_VARIABLE = "PGPASSWORD"  # noqa: S105
_MAX_ERROR_CHARACTERS = 600
_VERSION_TIMEOUT_SECONDS = 10.0
# "pg_dump (PostgreSQL) 16.11 (Ubuntu ...)"에서 주 번호를 읽습니다. "18beta1"처럼 점이 없는 판도 있습니다.
_TOOL_VERSION = re.compile(r"\(PostgreSQL\)\s+(\d+)")
_SERVER_VERSION = "SHOW server_version_num"
_DUMP_PATH_VARIABLE = "FRIDAY_BACKUP_PG_DUMP_PATH"
_RESTORE_PATH_VARIABLE = "FRIDAY_BACKUP_PG_RESTORE_PATH"


def parse_tool_major(version_output: str) -> int | None:
    """
    `pg_dump --version`의 출력에서 판의 주 번호를 읽습니다.

    @param version_output: 프로그램이 내놓은 글
    @returns: 주 번호. 읽지 못하면 None
    """
    match = _TOOL_VERSION.search(version_output)
    return None if match is None else int(match.group(1))


class PostgresDumper:
    """
    pg_dump와 pg_restore로 DB 전체를 떠 내고 되살리는 구현.

    @param database: DB 접속 정보
    @param pg_dump_path: pg_dump의 이름이나 위치(환경변수에서 읽은 값)
    @param pg_restore_path: pg_restore의 이름이나 위치(환경변수에서 읽은 값)
    @param timeout_seconds: 한 번 부를 때 주는 시간의 한도
    """

    def __init__(
        self,
        *,
        database: DatabaseSettings,
        pg_dump_path: str,
        pg_restore_path: str,
        timeout_seconds: float,
    ) -> None:
        self._database = database
        self._pg_dump_path = pg_dump_path
        self._pg_restore_path = pg_restore_path
        self._timeout_seconds = timeout_seconds

    def _connection_arguments(self) -> list[str]:
        """접속할 곳을 가리키는 인자. 비밀번호는 들어 있지 않습니다."""
        return [
            "--host",
            self._database.host,
            "--port",
            str(self._database.port),
            "--username",
            self._database.user,
            "--no-password",
        ]

    async def dump(self, target: Path) -> None:
        await self._ensure_same_major(self._pg_dump_path, _DUMP_PATH_VARIABLE)
        arguments = [
            *self._connection_arguments(),
            "--format",
            "custom",
            # 다른 PC의 다른 계정으로 되살릴 수 있게 소유자와 권한은 넣지 않습니다.
            "--no-owner",
            "--no-privileges",
            "--file",
            str(target),
            self._database.name,
        ]
        await self._run(self._pg_dump_path, arguments, action="DB를 떠 내지")

    async def restore(self, source: Path) -> None:
        arguments = [
            *self._connection_arguments(),
            "--dbname",
            self._database.name,
            # 같은 이름의 테이블이 있으면 지우고 다시 만듭니다.
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-privileges",
            # 중간에 실패하면 아무것도 바꾸지 않게 한 번에 적용합니다.
            "--single-transaction",
            str(source),
        ]
        await self._run(self._pg_restore_path, arguments, action="DB를 되살리지")

    async def ensure_restorable(self) -> None:
        """
        pg_restore가 있고 DB 서버와 같은 판인지 확인합니다. DB에 손대기 전에 부릅니다.

        @raises DatabaseDumpError: 프로그램이 없거나 판이 다를 때
        """
        await self._ensure_same_major(self._pg_restore_path, _RESTORE_PATH_VARIABLE)

    async def _ensure_same_major(self, program: str, path_variable: str) -> None:
        """
        프로그램과 DB 서버의 판(주 번호)이 같은지 봅니다.

        @param program: pg_dump나 pg_restore의 이름이나 위치
        @param path_variable: 그 프로그램의 위치를 적는 환경변수의 이름. 안내에 씁니다.
        @raises DatabaseDumpError: 판을 알 수 없거나 서로 다를 때
        """
        tool_major = await self._tool_major(program)
        server_major = await self._server_major()
        if tool_major == server_major:
            return
        raise DatabaseDumpError(
            f"{program}({tool_major})와 PostgreSQL 서버({server_major})의 판이 다릅니다. "
            f"서버와 같은 판의 프로그램 위치를 {path_variable}에 적으세요."
        )

    async def _tool_major(self, program: str) -> int:
        """프로그램에 판을 물어 주 번호를 읽습니다."""
        try:
            process = await asyncio.create_subprocess_exec(
                program,
                "--version",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            async with asyncio.timeout(_VERSION_TIMEOUT_SECONDS):
                output, _ = await process.communicate()
        except (OSError, TimeoutError) as error:
            raise DatabaseDumpError(f"{program}을(를) 실행할 수 없습니다") from error

        major = parse_tool_major(output.decode("utf-8", errors="replace"))
        if major is None:
            raise DatabaseDumpError(f"{program}의 판을 알 수 없습니다")
        return major

    async def _server_major(self) -> int:
        """DB 서버에 판을 물어 주 번호를 읽습니다."""
        try:
            async with asyncio.timeout(_VERSION_TIMEOUT_SECONDS):
                connection = await asyncpg.connect(
                    host=self._database.host,
                    port=self._database.port,
                    user=self._database.user,
                    password=self._database.password.get_secret_value(),
                    database=self._database.name,
                )
                try:
                    version_number = await connection.fetchval(_SERVER_VERSION)
                finally:
                    await connection.close()
        except (OSError, TimeoutError, asyncpg.PostgresError) as error:
            raise DatabaseDumpError("DB 서버의 판을 읽지 못했습니다") from error
        # server_version_num은 160011처럼 주 번호에 10000을 곱한 수로 시작합니다.
        return int(version_number) // 10000

    async def _run(self, program: str, arguments: Sequence[str], *, action: str) -> None:
        """
        프로그램 하나를 돌리고 끝나기를 기다립니다.

        @raises DatabaseDumpError 프로그램이 없거나, 시간 한도를 넘거나, 실패로 끝났을 때
        """
        # 1) 비밀번호는 자식 프로세스의 환경변수로만 넘깁니다.
        environment = dict(os.environ)
        environment[_PASSWORD_VARIABLE] = self._database.password.get_secret_value()

        # 2) 프로그램을 띄웁니다.
        try:
            process = await asyncio.create_subprocess_exec(
                program,
                *arguments,
                env=environment,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            raise DatabaseDumpError(f"{program}을(를) 실행할 수 없습니다") from error

        # 3) 끝나기를 기다립니다. 한도를 넘으면 멈춥니다.
        try:
            async with asyncio.timeout(self._timeout_seconds):
                _, error_output = await process.communicate()
        except TimeoutError as error:
            process.kill()
            await process.wait()
            raise DatabaseDumpError(f"{action} 못했습니다: 시간 한도를 넘었습니다") from error
        except asyncio.CancelledError:
            process.kill()
            await process.wait()
            raise

        if process.returncode == 0:
            return
        message = error_output.decode("utf-8", errors="replace").strip()
        logger.warning("%s가 실패로 끝났습니다(%s)", program, process.returncode)
        raise DatabaseDumpError(f"{action} 못했습니다: {message[-_MAX_ERROR_CHARACTERS:]}")
