"""
@file database.py
@description 설치(DEP-INST-01) — DB의 계정과 데이터베이스를 만들고 테이블을 최신으로 올리는 단계입니다.
@module deploy.steps.database
"""

import asyncio
from collections.abc import Callable

from pydantic import ValidationError

from deploy.postgres_admin import DatabaseAdmin, DatabaseAdminError, DatabaseState, PrepareOutcome
from deploy.step import StepResult, StepStatus
from shared.config.settings import DatabaseSettings

_ADMIN_PASSWORD_VARIABLE = "FRIDAY_INSTALL_PG_ADMIN_PASSWORD"  # noqa: S105 - 환경변수의 이름입니다.
_RESET_OPTION = "--reset-db-password"


class DatabaseStep:
    """
    DB를 쓸 수 있게 맞추는 단계.

    @param admin: PostgreSQL에 일을 시키는 어댑터
    @param load_account: `.env`의 DB 설정을 읽는 함수. 앞 단계가 `.env`를 만든 뒤에 불립니다.
    @param migrate: 변경 이력을 끝까지 적용하는 함수
    @param script_heads: 저장소의 변경 이력이 가리키는 끝들을 주는 함수
    @param admin_user: PostgreSQL 관리자 계정의 이름
    @param ask_admin_password: 관리자 계정의 암호를 받아 오는 함수. 받을 수 없으면 None
    @param reset_password: 계정이 이미 있을 때 암호를 `.env`의 값으로 바꿔도 되는지
    """

    id = "database"
    title = "DB 계정, 데이터베이스, 테이블"
    optional = False

    def __init__(
        self,
        *,
        admin: DatabaseAdmin,
        load_account: Callable[[], DatabaseSettings],
        migrate: Callable[[DatabaseSettings], None],
        script_heads: Callable[[], list[str]],
        admin_user: str,
        ask_admin_password: Callable[[str], str | None],
        reset_password: bool,
    ) -> None:
        self._admin = admin
        self._load_account = load_account
        self._migrate = migrate
        self._script_heads = script_heads
        self._admin_user = admin_user
        self._ask_admin_password = ask_admin_password
        self._reset_password = reset_password

    async def check(self) -> StepResult:
        """프라이데이의 계정으로 접속되고, 테이블이 최신인지 봅니다."""
        account = self._read_account()
        if account is None:
            return self._unreadable()

        state = await self._admin.probe(account)
        if state is DatabaseState.NO_SERVER:
            return self._no_server(account)
        if state is not DatabaseState.READY:
            return StepResult(
                StepStatus.ACTION,
                f"계정({account.user})이나 데이터베이스({account.name})가 없습니다.",
            )
        if not await self._is_current(account):
            return StepResult(StepStatus.ACTION, "테이블을 최신으로 올려야 합니다.")
        return StepResult(StepStatus.OK, f"{account.name}에 접속되고 테이블이 최신입니다.")

    async def apply(self) -> StepResult:
        """계정과 데이터베이스가 없으면 관리자 계정으로 만들고, 변경 이력을 끝까지 적용합니다."""
        account = self._read_account()
        if account is None:
            return self._unreadable()

        # 1) 접속해 보고, 안 되면 관리자 계정으로 계정과 데이터베이스를 만듭니다.
        state = await self._admin.probe(account)
        if state is DatabaseState.NO_SERVER:
            return self._no_server(account)
        made: list[str] = []
        if state is not DatabaseState.READY:
            prepared = await self._prepare(account)
            if isinstance(prepared, StepResult):
                return prepared
            made = _describe(prepared, account)

        # 2) 변경 이력을 적용합니다. 적용기는 자기 이벤트 루프를 쓰므로 다른 스레드에서 부릅니다.
        if not await self._is_current(account):
            await asyncio.to_thread(self._migrate, account)
            made.append("테이블을 최신으로 올렸습니다")

        if not made:
            return StepResult(StepStatus.OK, f"{account.name}에 접속되고 테이블이 최신입니다.")
        return StepResult(StepStatus.DONE, ". ".join(made) + ".")

    async def _prepare(self, account: DatabaseSettings) -> PrepareOutcome | StepResult:
        """관리자의 암호를 받아 계정과 데이터베이스를 만듭니다. 사용자가 할 일이 남으면 그 결과를 줍니다."""
        admin_password = self._ask_admin_password(self._admin_user)
        if not admin_password:
            return StepResult(
                StepStatus.ACTION,
                "계정과 데이터베이스를 만들려면 PostgreSQL 관리자 계정의 암호가 필요합니다.",
                hints=(
                    f"다시 실행해 암호를 입력하거나, 환경변수 {_ADMIN_PASSWORD_VARIABLE}에 넣어 실행하세요.",
                ),
            )
        try:
            outcome = await self._admin.prepare(
                account,
                admin_user=self._admin_user,
                admin_password=admin_password,
                reset_password=self._reset_password,
            )
        except DatabaseAdminError as error:
            return StepResult(StepStatus.FAILED, str(error))

        if outcome.password_mismatch:
            return StepResult(
                StepStatus.ACTION,
                f"계정({account.user})이 이미 있는데 .env의 암호와 다릅니다.",
                hints=(
                    ".env의 FRIDAY_DB_PASSWORD에 그 계정의 암호를 적거나,",
                    f"{_RESET_OPTION}를 붙여 다시 실행하면 계정의 암호를 .env의 값으로 바꿉니다.",
                ),
            )
        return outcome

    async def _is_current(self, account: DatabaseSettings) -> bool:
        """DB에 적용된 이력이 저장소의 이력과 같은지 봅니다."""
        applied = await self._admin.applied_revisions(account)
        return sorted(applied) == sorted(self._script_heads())

    def _read_account(self) -> DatabaseSettings | None:
        """`.env`의 DB 설정을 읽습니다. 값이 모자라면 None."""
        try:
            return self._load_account()
        except ValidationError:
            return None

    @staticmethod
    def _unreadable() -> StepResult:
        return StepResult(
            StepStatus.ACTION,
            ".env의 DB 설정(FRIDAY_DB_*)을 읽지 못했습니다.",
            hints=("FRIDAY_DB_PASSWORD가 비어 있지 않은지 확인하세요.",),
        )

    @staticmethod
    def _no_server(account: DatabaseSettings) -> StepResult:
        return StepResult(
            StepStatus.ACTION,
            f"PostgreSQL에 닿지 못했습니다({account.host}:{account.port}).",
            hints=("PostgreSQL이 설치되어 있고 서비스가 떠 있는지 확인하세요.",),
        )


def _describe(outcome: PrepareOutcome, account: DatabaseSettings) -> list[str]:
    """만든 것을 사람이 읽는 말로 적습니다."""
    made: list[str] = []
    if outcome.created_role:
        made.append(f"계정({account.user})을 만들었습니다")
    if outcome.changed_password:
        made.append(f"계정({account.user})의 암호를 .env의 값으로 바꿨습니다")
    if outcome.created_database:
        made.append(f"데이터베이스({account.name})를 만들었습니다")
    return made
