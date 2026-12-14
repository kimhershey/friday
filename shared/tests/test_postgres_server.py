"""
@file test_postgres_server.py
@description 내장 PostgreSQL을 만들고 띄우고 내리는 어댑터가 프로그램을 어떻게 부르는지 가짜 실행기로 확인합니다.
@module shared.tests.test_postgres_server
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from pydantic import SecretStr

from shared.config.settings import DatabaseServerSettings, DatabaseSettings, LoggingSettings
from shared.system.commands import CommandResult
from shared.system.postgres_server import (
    PostgresServer,
    PostgresServerError,
    PostgresServerLayout,
    build_postgres_server,
    running_server,
)

_PASSWORD = "initial-secret"
_NOT_RUNNING = 3


class _FakeRunner:
    """
    부른 명령을 적어 두고, 서버가 떠 있는지를 흉내 내는 실행기.

    @param fail: 실패하게 할 명령(`initdb`, `start`, `stop`)
    """

    def __init__(self, *, running: bool = False, fail: str | None = None) -> None:
        self.running = running
        self.fail = fail
        self.calls: list[list[str]] = []
        self.quiet_calls: list[list[str]] = []
        self.password_seen: str | None = None
        self.password_file: Path | None = None

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> CommandResult:
        self.calls.append(list(argv))
        program = Path(argv[0]).name
        if program == "initdb":
            return self._initdb(argv)
        if argv[1] == "status":
            return CommandResult(exit_code=0 if self.running else _NOT_RUNNING, output="")
        if argv[1] == "stop":
            if self.fail == "stop":
                return CommandResult(exit_code=1, output="server does not shut down")
            self.running = False
        return CommandResult(exit_code=0, output="")

    async def run_without_output(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> CommandResult:
        self.quiet_calls.append(list(argv))
        if self.fail == "start":
            return CommandResult(exit_code=1, output="")
        self.running = True
        return CommandResult(exit_code=0, output="")

    def _initdb(self, argv: Sequence[str]) -> CommandResult:
        """암호 파일을 읽어 두고, 자료 폴더가 생긴 것처럼 만듭니다."""
        password_file = next(arg for arg in argv if arg.startswith("--pwfile=")).split("=", 1)[1]
        self.password_file = Path(password_file)
        self.password_seen = self.password_file.read_text(encoding="utf-8")
        if self.fail == "initdb":
            return CommandResult(exit_code=1, output="initdb: error: could not create directory")
        data_dir = Path(argv[argv.index("-D") + 1])
        data_dir.mkdir(parents=True)
        (data_dir / "PG_VERSION").write_text("17\n", encoding="utf-8")
        return CommandResult(exit_code=0, output="")


def _exists(path: Path) -> bool:
    """파일이 남아 있는지 봅니다."""
    return path.exists()


def _has_data(layout: PostgresServerLayout) -> bool:
    """자료 폴더가 만들어져 있는지 파일로 봅니다."""
    return (layout.data_dir / "PG_VERSION").is_file()


def _layout(tmp_path: Path) -> PostgresServerLayout:
    return PostgresServerLayout(
        bin_dir=tmp_path / "pgsql" / "bin",
        data_dir=tmp_path / "data" / "var" / "pgdata",
        log_dir=tmp_path / "data" / "var" / "logs",
        host="127.0.0.1",
        port=55432,
        start_timeout_seconds=60,
        stop_timeout_seconds=30,
    )


async def test_initialize_creates_the_data_folder_with_a_password_file(tmp_path: Path) -> None:
    runner = _FakeRunner()
    layout = _layout(tmp_path)
    server = PostgresServer(runner, layout)
    was_initialized = _has_data(layout)

    await server.initialize(superuser="friday", password=_PASSWORD)

    assert was_initialized is False
    assert server.is_initialized is True
    command = runner.calls[0]
    assert Path(command[0]).name == "initdb"
    assert command[command.index("-U") + 1] == "friday"
    assert "--auth=scram-sha-256" in command
    assert "--encoding=UTF8" in command
    # 오류 메시지를 읽을 수 있게 영어로 둡니다.
    assert "--locale=C" in command
    # 암호는 파일로만 넘기고, 명령줄에는 남기지 않으며, 파일은 곧 지웁니다.
    assert runner.password_seen == _PASSWORD
    assert all(_PASSWORD not in argument for argument in command)
    assert runner.password_file is not None
    assert _exists(runner.password_file) is False
    # Windows의 initdb가 읽을 수 있게, 임시 폴더가 아니라 자료 폴더의 곁에 둡니다.
    assert runner.password_file.parent == layout.data_dir.parent


async def test_initialize_failure_is_reported_without_the_password(tmp_path: Path) -> None:
    server = PostgresServer(_FakeRunner(fail="initdb"), _layout(tmp_path))

    with pytest.raises(PostgresServerError) as raised:
        await server.initialize(superuser="friday", password=_PASSWORD)

    assert "could not create directory" in str(raised.value)
    assert _PASSWORD not in str(raised.value)


async def test_start_waits_for_the_server_without_capturing_its_output(tmp_path: Path) -> None:
    runner = _FakeRunner()
    layout = _layout(tmp_path)
    server = PostgresServer(runner, layout)

    await server.start()

    # 남는 프로세스가 출력의 길을 쥐지 않게, 출력을 받지 않는 방식으로 부릅니다.
    assert len(runner.quiet_calls) == 1
    command = runner.quiet_calls[0]
    assert command[1] == "start"
    assert command[command.index("-D") + 1] == str(layout.data_dir)
    assert "-w" in command
    assert command[command.index("-l") + 1] == str(layout.log_dir / "postgres.log")
    # 포트와 듣는 주소는 설정을 따르고, 이 PC 안에서만 듣습니다.
    assert command[command.index("-o") + 1] == "-p 55432 -c listen_addresses=127.0.0.1"
    assert layout.log_dir.is_dir()


async def test_start_does_nothing_when_the_server_is_already_up(tmp_path: Path) -> None:
    runner = _FakeRunner(running=True)

    await PostgresServer(runner, _layout(tmp_path)).start()

    assert runner.quiet_calls == []


async def test_start_failure_points_to_the_server_log(tmp_path: Path) -> None:
    server = PostgresServer(_FakeRunner(fail="start"), _layout(tmp_path))

    with pytest.raises(PostgresServerError) as raised:
        await server.start()

    assert "postgres.log" in str(raised.value)


async def test_stop_shuts_the_server_down_fast_and_only_when_it_is_up(tmp_path: Path) -> None:
    runner = _FakeRunner(running=True)
    server = PostgresServer(runner, _layout(tmp_path))

    await server.stop()
    await server.stop()

    stops = [call for call in runner.calls if call[1] == "stop"]
    assert len(stops) == 1
    assert stops[0][stops[0].index("-m") + 1] == "fast"
    assert runner.running is False


async def test_stop_failure_is_reported(tmp_path: Path) -> None:
    server = PostgresServer(_FakeRunner(running=True, fail="stop"), _layout(tmp_path))

    with pytest.raises(PostgresServerError):
        await server.stop()


async def test_running_server_stops_only_what_it_started(tmp_path: Path) -> None:
    layout = _layout(tmp_path)
    layout.data_dir.mkdir(parents=True)
    (layout.data_dir / "PG_VERSION").write_text("17\n", encoding="utf-8")

    # 1) 내려가 있던 서버는 띄웠다가 끝날 때 내립니다.
    stopped = _FakeRunner()
    seen_inside: list[bool] = []
    async with running_server(PostgresServer(stopped, layout)):
        seen_inside.append(stopped.running)
    assert seen_inside == [True]
    assert stopped.running is False

    # 2) 이미 떠 있던 서버는 그대로 둡니다.
    already = _FakeRunner(running=True)
    async with running_server(PostgresServer(already, layout)):
        pass
    assert already.running is True

    # 3) 내장 DB를 쓰지 않는 설치에서는 아무 일도 하지 않습니다.
    async with running_server(None):
        pass


def test_server_is_built_only_for_installs_that_carry_postgres(tmp_path: Path) -> None:
    database = DatabaseSettings(password=SecretStr(_PASSWORD), port=55440, _env_file=None)
    logging = LoggingSettings(_env_file=None)
    runner = _FakeRunner()

    # 함께 설치된 PostgreSQL이 없으면 만들지 않습니다.
    without = DatabaseServerSettings(bin_dir=None, _env_file=None)
    assert without.is_managed is False
    assert (
        build_postgres_server(server=without, database=database, logging=logging, runner=runner)
        is None
    )

    # 있어도 꺼 두었으면 만들지 않습니다(따로 깔아 둔 PostgreSQL을 쓰는 경우).
    disabled = DatabaseServerSettings(bin_dir=tmp_path, enabled=False, _env_file=None)
    assert (
        build_postgres_server(server=disabled, database=database, logging=logging, runner=runner)
        is None
    )

    managed = DatabaseServerSettings(bin_dir=tmp_path, _env_file=None)
    assert managed.is_managed is True
    assert (
        build_postgres_server(server=managed, database=database, logging=logging, runner=runner)
        is not None
    )
