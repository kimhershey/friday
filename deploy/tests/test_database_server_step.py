"""
@file test_database_server_step.py
@description 내장 DB의 자료 폴더를 만들고 띄우고 데이터베이스를 만드는 단계를 가짜 서버로 확인합니다(DEP-INST-01).
@module deploy.tests.test_database_server_step
"""

from typing import cast

from pydantic import SecretStr

from deploy.catalog import InstallOptions, build_runtime_steps
from deploy.postgres_admin import (
    DatabaseAdminError,
    DatabaseState,
    PostgresAdmin,
    PrepareOutcome,
)
from deploy.step import StepStatus
from deploy.steps.database_server import DatabaseServerStep, choose_database_port
from deploy.tests.fakes import FakeRunner
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import DatabaseSettings
from shared.system.postgres_server import PostgresServer, PostgresServerError

_PASSWORD = "app-secret"


def _account() -> DatabaseSettings:
    return DatabaseSettings(
        host="127.0.0.1",
        port=55432,
        name="friday",
        user="friday",
        password=SecretStr(_PASSWORD),
        _env_file=None,
    )


class _FakeServer:
    """자료 폴더와 서버의 상태를 흉내 내는 내장 DB."""

    def __init__(
        self, *, initialized: bool = False, running: bool = False, fail: str | None = None
    ) -> None:
        self.is_initialized = initialized
        self.running = running
        self.fail = fail
        self.initialized_with: tuple[str, str] | None = None
        self.log_file = "postgres.log"

    async def initialize(self, *, superuser: str, password: str) -> None:
        if self.fail == "initialize":
            raise PostgresServerError("DB의 자료 폴더를 만들지 못했습니다.")
        self.initialized_with = (superuser, password)
        self.is_initialized = True

    async def is_running(self) -> bool:
        return self.running

    async def start(self) -> None:
        if self.fail == "start":
            raise PostgresServerError("내장 DB를 띄우지 못했습니다.")
        self.running = True


class _FakeAdmin:
    """서버가 떠 있을 때만 닿고, 데이터베이스가 만들어지면 준비됨으로 답하는 PostgreSQL."""

    def __init__(
        self, server: _FakeServer, *, has_database: bool = False, error: str | None = None
    ) -> None:
        self._server = server
        self.has_database = has_database
        self.error = error
        self.prepared: list[tuple[str, str, bool]] = []

    async def probe(self, account: DatabaseSettings) -> DatabaseState:
        if not self._server.running:
            return DatabaseState.NO_SERVER
        return DatabaseState.READY if self.has_database else DatabaseState.NO_DATABASE

    async def applied_revisions(self, account: DatabaseSettings) -> list[str]:
        return []

    async def prepare(
        self,
        account: DatabaseSettings,
        *,
        admin_user: str,
        admin_password: str,
        reset_password: bool,
    ) -> PrepareOutcome:
        self.prepared.append((admin_user, admin_password, reset_password))
        if self.error is not None:
            raise DatabaseAdminError(self.error)
        self.has_database = True
        return PrepareOutcome(created_database=True)


def _step(server: _FakeServer | None, admin: _FakeAdmin | None = None) -> DatabaseServerStep:
    return DatabaseServerStep(
        load_server=lambda: cast(PostgresServer | None, server),
        load_account=_account,
        admin=admin or _FakeAdmin(server or _FakeServer()),
    )


async def test_first_run_creates_the_data_folder_starts_and_creates_the_database() -> None:
    server = _FakeServer()
    admin = _FakeAdmin(server)
    step = _step(server, admin)
    assert (await step.check()).status is StepStatus.ACTION

    result = await step.apply()

    assert result.status is StepStatus.DONE
    # 자료 폴더를 처음 만드는 계정이 프라이데이의 계정이고, 그 계정으로 데이터베이스를 만듭니다.
    assert server.initialized_with == ("friday", _PASSWORD)
    assert server.running is True
    assert admin.prepared == [("friday", _PASSWORD, False)]
    assert (await step.check()).status is StepStatus.OK


async def test_later_runs_only_start_the_server() -> None:
    server = _FakeServer(initialized=True)
    admin = _FakeAdmin(server, has_database=True)
    step = _step(server, admin)
    assert (await step.check()).status is StepStatus.ACTION

    result = await step.apply()

    assert result.status is StepStatus.DONE
    assert server.initialized_with is None
    assert admin.prepared == []


async def test_running_server_with_its_database_needs_nothing() -> None:
    server = _FakeServer(initialized=True, running=True)
    step = _step(server, _FakeAdmin(server, has_database=True))

    assert (await step.check()).status is StepStatus.OK
    assert (await step.apply()).status is StepStatus.OK


async def test_step_is_skipped_when_postgres_is_not_bundled() -> None:
    step = _step(None)

    assert (await step.check()).status is StepStatus.SKIPPED
    assert (await step.apply()).status is StepStatus.SKIPPED


async def test_failures_are_reported_without_the_password() -> None:
    cannot_create = await _step(_FakeServer(fail="initialize")).apply()
    cannot_start = await _step(_FakeServer(initialized=True, fail="start")).apply()
    refused_server = _FakeServer(initialized=True, running=True)
    refused = await _step(refused_server, _FakeAdmin(refused_server, error="거절했습니다")).apply()

    for result in (cannot_create, cannot_start, refused):
        assert result.status is StepStatus.FAILED
        assert _PASSWORD not in result.detail


def test_database_port_skips_ports_that_are_taken() -> None:
    taken = {55432, 55433}

    assert choose_database_port(is_free=lambda port: port not in taken) == 55434
    assert choose_database_port(is_free=lambda port: True) == 55432
    # 끝까지 찾지 못하면 바라는 포트를 그대로 두고, 띄울 때의 오류로 알립니다.
    assert choose_database_port(is_free=lambda port: False) == 55432


def test_runtime_steps_prepare_only_what_the_installer_does_not_carry() -> None:
    options = InstallOptions(
        project_root=PROJECT_ROOT,
        admin_user="postgres",
        reset_db_password=False,
        ask_admin_password=lambda admin_user: None,
    )

    steps = build_runtime_steps(options, runner=FakeRunner(), admin=PostgresAdmin())

    # 준비물과 웹 빌드는 함께 설치되어 있으므로 확인하지 않습니다.
    assert [step.id for step in steps] == ["env", "database-server", "database", "storage"]
    assert all(not step.optional for step in steps)
