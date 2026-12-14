"""
@file postgres_server.py
@description 공용 기반 — 프라이데이가 직접 띄우고 내리는 내장 PostgreSQL을 다루는 어댑터입니다.
@module shared.system.postgres_server

설치 파일로 설치한 프라이데이는 PostgreSQL을 함께 놓고, 자료 폴더를 처음 만들고(`initdb`) 띄우고 내리는 일
(`pg_ctl`)을 스스로 합니다. 설치의 준비 단계, 작업 실행기, 복원 명령이 함께 씁니다.
PostgreSQL의 프로그램을 부르는 곳은 여기 하나입니다(규칙 7).

서버는 이 PC 안의 주소에서만 듣고, 암호로만 접속을 받습니다(scram-sha-256).
"""

import os
import secrets
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from shared.config.settings import DatabaseServerSettings, DatabaseSettings, LoggingSettings
from shared.system.commands import CommandResult

_INITDB = "initdb"
_PG_CTL = "pg_ctl"
_VERSION_FILE = "PG_VERSION"
# 암호를 initdb에 넘기는 잠깐 쓰는 파일의 이름(뒤에 무작위 글자가 붙습니다). 값이 아니라 이름입니다.
_PASSWORD_FILE_PREFIX = ".initdb-"  # noqa: S105
_PASSWORD_FILE_MODE = 0o600
_PASSWORD_FILE_TOKEN_BYTES = 8
_ENCODING = "utf-8"
_AUTH_METHOD = "scram-sha-256"
# 오류 메시지를 영어로 두어야 접속을 거절한 까닭을 읽을 수 있습니다(한국어 Windows에서는 메시지가 깨져 연결만 끊깁니다).
_LOCALE = "C"
_DATABASE_ENCODING = "UTF8"
_LOG_FILE = "postgres.log"
_INIT_TIMEOUT_SECONDS = 300.0
_STATUS_TIMEOUT_SECONDS = 15.0
# 띄우고 내릴 때, pg_ctl이 스스로 기다리는 시간에 더해 주는 여유.
_WAIT_MARGIN_SECONDS = 10.0
_STATUS_RUNNING = 0
_WINDOWS_PROGRAM_SUFFIX = ".exe"


class PostgresServerError(Exception):
    """내장 PostgreSQL을 만들거나 띄우거나 내리지 못했을 때의 오류."""


class ServerCommandRunner(Protocol):
    """내장 PostgreSQL의 프로그램을 부르는 약속."""

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = ...,
    ) -> CommandResult:
        """프로그램을 부르고 출력을 받습니다."""
        ...

    async def run_without_output(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = ...,
    ) -> CommandResult:
        """프로그램을 부르되 출력은 받지 않습니다. 뒤에 남는 프로세스를 띄울 때 씁니다."""
        ...


@dataclass(frozen=True)
class PostgresServerLayout:
    """
    내장 PostgreSQL이 놓인 곳과 듣는 곳.

    @param bin_dir: `pg_ctl`, `initdb`가 있는 폴더
    @param data_dir: DB의 자료가 놓이는 폴더
    @param log_dir: 서버의 로그 파일을 둘 폴더
    @param host: 서버가 들을 주소(이 PC 안의 주소)
    @param port: 서버가 들을 포트
    @param start_timeout_seconds: 뜨기를 기다리는 시간
    @param stop_timeout_seconds: 내려가기를 기다리는 시간
    """

    bin_dir: Path
    data_dir: Path
    log_dir: Path
    host: str
    port: int
    start_timeout_seconds: float
    stop_timeout_seconds: float


def _write_private_file(path: Path, text: str) -> None:
    """이 사용자만 읽고 쓰는 새 파일에 글을 씁니다. 같은 이름의 파일이 있으면 실패합니다."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _PASSWORD_FILE_MODE)
    with os.fdopen(descriptor, "w", encoding=_ENCODING) as stream:
        stream.write(text)


class PostgresServer:
    """
    내장 PostgreSQL 하나를 만들고 띄우고 내리는 구현.

    @param runner: 바깥 프로그램을 부르는 실행기
    @param layout: 서버가 놓인 곳과 듣는 곳
    """

    def __init__(self, runner: ServerCommandRunner, layout: PostgresServerLayout) -> None:
        self._runner = runner
        self._layout = layout

    @property
    def is_initialized(self) -> bool:
        """자료 폴더가 만들어져 있는지."""
        return (self._layout.data_dir / _VERSION_FILE).is_file()

    async def initialize(self, *, superuser: str, password: str) -> None:
        """
        자료 폴더를 처음 만듭니다. 처음 만드는 계정이 이 서버의 관리자입니다.

        암호는 자료 폴더의 곁에 잠깐 두는 파일로 `initdb`에 넘기고 곧 지웁니다. 명령줄과 로그에는 남기지 않습니다(규칙 8).

        @param superuser: 처음 만드는 계정의 이름
        @param password: 그 계정의 암호
        @raises PostgresServerError: 만들지 못했을 때
        """
        parent = self._layout.data_dir.parent
        parent.mkdir(parents=True, exist_ok=True)

        # 암호 파일은 자료 폴더의 곁에 둡니다. Windows의 initdb는 관리자 권한을 내려놓고 다시 뜨는데,
        # 그 프로세스는 임시 폴더(만든 사람만 읽게 잠긴 폴더)를 읽지 못합니다.
        password_file = (
            parent / f"{_PASSWORD_FILE_PREFIX}{secrets.token_hex(_PASSWORD_FILE_TOKEN_BYTES)}"
        )
        try:
            _write_private_file(password_file, password)
            result = await self._runner.run(
                [
                    self._program(_INITDB),
                    "-D",
                    str(self._layout.data_dir),
                    "-U",
                    superuser,
                    f"--pwfile={password_file}",
                    f"--auth={_AUTH_METHOD}",
                    f"--encoding={_DATABASE_ENCODING}",
                    f"--locale={_LOCALE}",
                ],
                timeout_seconds=_INIT_TIMEOUT_SECONDS,
            )
        finally:
            password_file.unlink(missing_ok=True)
        if not result.succeeded:
            raise PostgresServerError(
                f"DB의 자료 폴더를 만들지 못했습니다.\n{result.tail()}".rstrip()
            )

    async def is_running(self) -> bool:
        """
        이 자료 폴더의 서버가 떠 있는지 봅니다.

        @returns: 떠 있으면 True
        """
        result = await self._runner.run(
            [self._program(_PG_CTL), "status", "-D", str(self._layout.data_dir)],
            timeout_seconds=_STATUS_TIMEOUT_SECONDS,
        )
        return result.exit_code == _STATUS_RUNNING

    async def start(self) -> None:
        """
        서버를 띄우고 접속을 받을 때까지 기다립니다. 이미 떠 있으면 그대로 둡니다.

        @raises PostgresServerError: 띄우지 못했을 때
        """
        if await self.is_running():
            return
        layout = self._layout
        layout.log_dir.mkdir(parents=True, exist_ok=True)
        wait_seconds = int(layout.start_timeout_seconds)
        # 포트와 듣는 주소는 설정(.env)을 따르도록 띄울 때마다 넘깁니다.
        server_options = f"-p {layout.port} -c listen_addresses={layout.host}"
        result = await self._runner.run_without_output(
            [
                self._program(_PG_CTL),
                "start",
                "-D",
                str(layout.data_dir),
                "-w",
                "-t",
                str(wait_seconds),
                "-l",
                str(self.log_file),
                "-o",
                server_options,
            ],
            timeout_seconds=layout.start_timeout_seconds + _WAIT_MARGIN_SECONDS,
        )
        if not result.succeeded:
            raise PostgresServerError(
                f"내장 DB를 띄우지 못했습니다. 로그를 확인하세요: {self.log_file}"
            )

    async def stop(self) -> None:
        """
        서버를 내립니다. 하던 일을 마무리하고 접속을 끊습니다. 떠 있지 않으면 아무 일도 하지 않습니다.

        @raises PostgresServerError: 내리지 못했을 때
        """
        if not await self.is_running():
            return
        layout = self._layout
        result = await self._runner.run(
            [
                self._program(_PG_CTL),
                "stop",
                "-D",
                str(layout.data_dir),
                "-m",
                "fast",
                "-w",
                "-t",
                str(int(layout.stop_timeout_seconds)),
            ],
            timeout_seconds=layout.stop_timeout_seconds + _WAIT_MARGIN_SECONDS,
        )
        if not result.succeeded:
            raise PostgresServerError(f"내장 DB를 내리지 못했습니다.\n{result.tail()}".rstrip())

    @property
    def log_file(self) -> Path:
        """서버의 로그 파일."""
        return self._layout.log_dir / _LOG_FILE

    def _program(self, name: str) -> str:
        """PostgreSQL의 프로그램 하나의 위치. Windows의 실행 파일 이름이 있으면 그것을 씁니다."""
        windows_program = self._layout.bin_dir / f"{name}{_WINDOWS_PROGRAM_SUFFIX}"
        if windows_program.is_file():
            return str(windows_program)
        return str(self._layout.bin_dir / name)


def build_postgres_server(
    *,
    server: DatabaseServerSettings,
    database: DatabaseSettings,
    logging: LoggingSettings,
    runner: ServerCommandRunner,
) -> PostgresServer | None:
    """
    설정을 읽어 내장 PostgreSQL의 어댑터를 만듭니다.

    @param server: 내장 PostgreSQL의 설정
    @param database: DB 접속 정보. 서버가 들을 주소와 포트를 여기서 읽습니다.
    @param logging: 로그 설정. 서버의 로그 파일을 둘 폴더를 읽습니다.
    @param runner: 바깥 프로그램을 부르는 실행기
    @returns: 어댑터. 프라이데이가 PostgreSQL을 직접 띄우지 않는 설치면 None
    """
    if not server.is_managed or server.bin_dir is None:
        return None
    return PostgresServer(
        runner,
        PostgresServerLayout(
            bin_dir=server.bin_dir,
            data_dir=server.resolved_data_dir,
            log_dir=logging.resolved_dir,
            host=database.host,
            port=database.port,
            start_timeout_seconds=server.start_timeout_seconds,
            stop_timeout_seconds=server.stop_timeout_seconds,
        ),
    )


@asynccontextmanager
async def running_server(server: PostgresServer | None) -> AsyncIterator[None]:
    """
    일하는 동안 내장 PostgreSQL을 띄워 둡니다. 여기서 띄웠으면 끝날 때 내리고, 이미 떠 있었으면 그대로 둡니다.

    프라이데이를 멈춘 채로 돌리는 명령(복원)에 씁니다.

    @param server: 내장 DB의 어댑터. 프라이데이가 DB를 직접 띄우지 않는 설치면 None
    @raises PostgresServerError: 띄우지 못했을 때
    """
    if server is None or not server.is_initialized or await server.is_running():
        yield
        return
    await server.start()
    try:
        yield
    finally:
        await server.stop()
