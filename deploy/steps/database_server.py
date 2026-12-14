"""
@file database_server.py
@description 설치(DEP-INST-01) — 함께 설치된 PostgreSQL(내장 DB)의 자료 폴더를 만들고 띄우는 단계입니다.
@module deploy.steps.database_server

설치 파일로 설치한 프라이데이는 PostgreSQL을 함께 놓으므로, 사용자가 PostgreSQL을 따로 깔거나 관리자 암호를
넣지 않아도 됩니다. 이 단계가 자료 폴더를 처음 만들고(`.env`의 계정과 암호로), 서버를 띄우고,
데이터베이스를 만듭니다. 테이블은 뒤의 단계(`database`)가 올립니다.
함께 설치된 PostgreSQL이 없는 설치(저장소를 받아 그대로 돌릴 때)에서는 건너뜁니다.
"""

import socket
from collections.abc import Callable

from pydantic import ValidationError

from deploy.postgres_admin import DatabaseAdmin, DatabaseAdminError, DatabaseState
from deploy.step import StepResult, StepStatus
from shared.config.settings import DatabaseSettings
from shared.system.postgres_server import PostgresServer, PostgresServerError

# 따로 깔린 PostgreSQL의 기본 포트(5432)와 겹치지 않게 내장 DB는 다른 포트에서 시작해 찾습니다.
PREFERRED_PORT = 55432
_PORT_TRIES = 50
_LOOPBACK = "127.0.0.1"


def choose_database_port(
    preferred: int = PREFERRED_PORT,
    *,
    is_free: Callable[[int], bool] | None = None,
) -> int:
    """
    내장 DB가 들을 포트를 고릅니다. 바라는 포트가 쓰이고 있으면 그 뒤의 포트를 차례로 봅니다.

    @param preferred: 먼저 볼 포트
    @param is_free: 포트가 비어 있는지 보는 함수. 주지 않으면 실제로 열어 봅니다.
    @returns: 비어 있는 포트. 찾지 못하면 바라는 포트 그대로
    """
    check = is_free or _is_port_free
    for port in range(preferred, preferred + _PORT_TRIES):
        if check(port):
            return port
    return preferred


def _is_port_free(port: int) -> bool:
    """이 PC 안의 주소에서 포트를 열 수 있는지 봅니다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((_LOOPBACK, port))
        except OSError:
            return False
    return True


class DatabaseServerStep:
    """
    내장 DB를 쓸 수 있게 맞추는 단계.

    @param load_server: 내장 DB의 어댑터를 만드는 함수. 앞 단계가 `.env`를 만든 뒤에 불립니다.
        프라이데이가 DB를 직접 띄우지 않는 설치면 None을 줍니다.
    @param load_account: `.env`의 DB 설정을 읽는 함수
    @param admin: PostgreSQL에 일을 시키는 어댑터
    """

    id = "database-server"
    title = "내장 DB(함께 설치된 PostgreSQL)"
    optional = False

    def __init__(
        self,
        *,
        load_server: Callable[[], PostgresServer | None],
        load_account: Callable[[], DatabaseSettings],
        admin: DatabaseAdmin,
    ) -> None:
        self._load_server = load_server
        self._load_account = load_account
        self._admin = admin

    async def check(self) -> StepResult:
        """자료 폴더가 있고, 서버가 떠 있고, 프라이데이의 계정으로 접속되는지 봅니다."""
        account = self._read_account()
        if account is None:
            return self._unreadable()
        server = self._load_server()
        if server is None:
            return StepResult(StepStatus.SKIPPED, "함께 설치된 PostgreSQL을 쓰지 않는 설치입니다.")

        if not server.is_initialized:
            return StepResult(StepStatus.ACTION, "내장 DB의 자료 폴더가 아직 없습니다.")
        if not await server.is_running():
            return StepResult(StepStatus.ACTION, "내장 DB가 떠 있지 않습니다.")
        if await self._admin.probe(account) is not DatabaseState.READY:
            return StepResult(StepStatus.ACTION, f"데이터베이스({account.name})가 없습니다.")
        return StepResult(StepStatus.OK, f"내장 DB가 떠 있습니다({account.host}:{account.port}).")

    async def apply(self) -> StepResult:
        """자료 폴더를 만들고, 서버를 띄우고, 데이터베이스를 만듭니다. 이미 된 것은 그대로 둡니다."""
        account = self._read_account()
        if account is None:
            return self._unreadable()
        server = self._load_server()
        if server is None:
            return StepResult(StepStatus.SKIPPED, "함께 설치된 PostgreSQL을 쓰지 않는 설치입니다.")
        password = account.password.get_secret_value()
        made: list[str] = []

        try:
            # 1) 자료 폴더. 처음 만드는 계정이 프라이데이의 계정입니다.
            if not server.is_initialized:
                await server.initialize(superuser=account.user, password=password)
                made.append("자료 폴더를 만들었습니다")

            # 2) 서버
            if not await server.is_running():
                await server.start()
                made.append("서버를 띄웠습니다")
        except PostgresServerError as error:
            return StepResult(StepStatus.FAILED, str(error))

        # 3) 데이터베이스
        state = await self._admin.probe(account)
        if state is DatabaseState.NO_SERVER:
            return StepResult(
                StepStatus.FAILED,
                f"내장 DB를 띄웠지만 닿지 못했습니다({account.host}:{account.port}).",
                hints=(f"로그를 확인하세요: {server.log_file}",),
            )
        if state is not DatabaseState.READY:
            try:
                outcome = await self._admin.prepare(
                    account, admin_user=account.user, admin_password=password, reset_password=False
                )
            except DatabaseAdminError as error:
                return StepResult(
                    StepStatus.FAILED,
                    str(error),
                    hints=(
                        ".env의 FRIDAY_DB_USER나 FRIDAY_DB_PASSWORD를 내장 DB를 만든 뒤에 바꿨다면 처음 값으로 되돌리세요.",
                    ),
                )
            if outcome.created_database:
                made.append(f"데이터베이스({account.name})를 만들었습니다")

        if not made:
            return StepResult(
                StepStatus.OK, f"내장 DB가 떠 있습니다({account.host}:{account.port})."
            )
        return StepResult(StepStatus.DONE, ". ".join(made) + ".")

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
