"""
@file test_database_step.py
@description DB의 계정과 데이터베이스를 만들고 테이블을 올리는 단계를 가짜 PostgreSQL로 확인합니다(DEP-INST-01).
@module deploy.tests.test_database_step
"""

from pydantic import SecretStr

from deploy.postgres_admin import DatabaseAdminError, DatabaseState, PrepareOutcome
from deploy.step import StepStatus
from deploy.steps.database import DatabaseStep
from shared.config.settings import DatabaseSettings

_HEADS = ["a1", "b2"]
_ADMIN_PASSWORD = "admin-secret"


def _account() -> DatabaseSettings:
    return DatabaseSettings(
        host="127.0.0.1",
        port=5432,
        name="friday",
        user="friday",
        password=SecretStr("app-secret"),
        _env_file=None,
    )


class _FakeAdmin:
    """정해 둔 상태로 답하고, 시킨 일을 적어 두는 PostgreSQL."""

    def __init__(
        self,
        state: DatabaseState,
        *,
        revisions: list[str] | None = None,
        outcome: PrepareOutcome | None = None,
        error: str | None = None,
    ) -> None:
        self.state = state
        self.revisions = list(revisions or [])
        self.outcome = outcome or PrepareOutcome(created_role=True, created_database=True)
        self.error = error
        self.prepared: list[tuple[str, str, bool]] = []

    async def probe(self, account: DatabaseSettings) -> DatabaseState:
        return self.state

    async def applied_revisions(self, account: DatabaseSettings) -> list[str]:
        return list(self.revisions)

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
        if not self.outcome.password_mismatch:
            self.state = DatabaseState.READY
        return self.outcome


class _Rig:
    """단계와 가짜를 한데 묶은 시험대."""

    def __init__(
        self,
        admin: _FakeAdmin,
        *,
        admin_password: str | None = _ADMIN_PASSWORD,
        reset_password: bool = False,
    ) -> None:
        self.admin = admin
        self.migrated = 0
        self.asked: list[str] = []
        self._admin_password = admin_password
        self.step = DatabaseStep(
            admin=admin,
            load_account=_account,
            migrate=self._migrate,
            script_heads=lambda: list(_HEADS),
            admin_user="postgres",
            ask_admin_password=self._ask,
            reset_password=reset_password,
        )

    def _migrate(self, account: DatabaseSettings) -> None:
        self.migrated += 1
        self.admin.revisions = list(_HEADS)

    def _ask(self, admin_user: str) -> str | None:
        self.asked.append(admin_user)
        return self._admin_password


async def test_a_ready_database_with_current_tables_passes() -> None:
    rig = _Rig(_FakeAdmin(DatabaseState.READY, revisions=["b2", "a1"]))

    assert (await rig.step.check()).status is StepStatus.OK


async def test_old_tables_are_upgraded_without_the_admin_account() -> None:
    rig = _Rig(_FakeAdmin(DatabaseState.READY, revisions=["a1"]))

    assert (await rig.step.check()).status is StepStatus.ACTION
    result = await rig.step.apply()

    assert result.status is StepStatus.DONE
    assert rig.migrated == 1
    # 접속이 되면 관리자 계정을 쓰지 않고 암호도 묻지 않습니다.
    assert rig.asked == []
    assert rig.admin.prepared == []


async def test_a_new_pc_gets_account_database_and_tables() -> None:
    rig = _Rig(_FakeAdmin(DatabaseState.LOGIN_FAILED))

    result = await rig.step.apply()

    assert result.status is StepStatus.DONE
    assert rig.admin.prepared == [("postgres", _ADMIN_PASSWORD, False)]
    assert rig.migrated == 1
    assert "계정(friday)을 만들었습니다" in result.detail
    assert "데이터베이스(friday)를 만들었습니다" in result.detail
    # 암호는 결과의 글에 나오지 않습니다.
    assert _ADMIN_PASSWORD not in result.detail
    assert "app-secret" not in result.detail


async def test_without_the_admin_password_nothing_is_created() -> None:
    rig = _Rig(_FakeAdmin(DatabaseState.NO_DATABASE), admin_password=None)

    result = await rig.step.apply()

    assert result.status is StepStatus.ACTION
    assert "FRIDAY_INSTALL_PG_ADMIN_PASSWORD" in result.hints[0]
    assert rig.admin.prepared == []
    assert rig.migrated == 0


async def test_an_existing_account_with_another_password_is_left_alone() -> None:
    admin = _FakeAdmin(DatabaseState.LOGIN_FAILED, outcome=PrepareOutcome(password_mismatch=True))
    rig = _Rig(admin)

    result = await rig.step.apply()

    assert result.status is StepStatus.ACTION
    assert any("--reset-db-password" in hint for hint in result.hints)
    assert rig.migrated == 0


async def test_reset_option_is_passed_to_the_admin() -> None:
    admin = _FakeAdmin(DatabaseState.LOGIN_FAILED, outcome=PrepareOutcome(changed_password=True))
    rig = _Rig(admin, reset_password=True)

    result = await rig.step.apply()

    assert result.status is StepStatus.DONE
    assert admin.prepared == [("postgres", _ADMIN_PASSWORD, True)]
    assert "암호를 .env의 값으로 바꿨습니다" in result.detail


async def test_a_wrong_admin_password_fails_with_the_reason() -> None:
    rig = _Rig(_FakeAdmin(DatabaseState.LOGIN_FAILED, error="관리자 계정으로 접속하지 못했습니다."))

    result = await rig.step.apply()

    assert result.status is StepStatus.FAILED
    assert "관리자 계정으로 접속하지 못했습니다." in result.detail
    assert rig.migrated == 0


async def test_a_stopped_postgres_is_left_for_the_user() -> None:
    rig = _Rig(_FakeAdmin(DatabaseState.NO_SERVER))

    checked = await rig.step.check()
    applied = await rig.step.apply()

    assert checked.status is StepStatus.ACTION
    assert applied.status is StepStatus.ACTION
    assert "127.0.0.1:5432" in applied.detail
    assert rig.asked == []
