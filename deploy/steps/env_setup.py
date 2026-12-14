"""
@file env_setup.py
@description 설치(DEP-INST-01) — `.env`를 만들고 DB 암호와 서비스 토큰을 만들어 넣는 단계입니다.
@module deploy.steps.env_setup
"""

import secrets
from collections.abc import Callable, Mapping
from pathlib import Path

from deploy.env_file import (
    DATABASE_PASSWORD_KEY,
    fill_values,
    missing_secrets,
    repeated_tokens,
    set_values,
)
from deploy.step import StepResult, StepStatus
from shared.protocol.service_token import generate_service_token

_ENCODING = "utf-8"
_PASSWORD_BYTES = 24


def _generate_password() -> str:
    """DB 계정의 암호를 만듭니다. 영문, 숫자, `-`, `_`만 나와 SQL과 주소에 그대로 넣을 수 있습니다."""
    return secrets.token_urlsafe(_PASSWORD_BYTES)


class EnvFileStep:
    """
    `.env`와 비밀 값을 맞추는 단계.

    @param env_path: `.env`의 위치
    @param example_path: `.env.example`의 위치
    @param make_token: 서비스 토큰을 만드는 함수
    @param make_password: DB 암호를 만드는 함수
    @param first_values: `.env`를 처음 만들 때만 예시의 값 대신 적을 값을 주는 함수. 이미 있는 `.env`는 건드리지 않습니다.
    """

    id = "env"
    title = "설정 파일(.env)과 비밀 값"
    optional = False

    def __init__(
        self,
        *,
        env_path: Path,
        example_path: Path,
        make_token: Callable[[], str] = generate_service_token,
        make_password: Callable[[], str] = _generate_password,
        first_values: Callable[[], Mapping[str, str]] | None = None,
    ) -> None:
        self._env_path = env_path
        self._example_path = example_path
        self._make_token = make_token
        self._make_password = make_password
        self._first_values = first_values

    async def check(self) -> StepResult:
        """`.env`가 있고 비밀 값이 모두 채워져 있는지 봅니다."""
        if not self._env_path.is_file():
            return StepResult(StepStatus.ACTION, ".env가 없습니다.")
        text = self._env_path.read_text(encoding=_ENCODING)

        missing = missing_secrets(text)
        if missing:
            return StepResult(StepStatus.ACTION, f"비어 있는 값: {', '.join(missing)}")
        repeated = repeated_tokens(text)
        if repeated:
            return StepResult(
                StepStatus.ACTION,
                f"서비스 토큰이 서로 같습니다: {', '.join(repeated)}",
                hints=("연결마다 다른 값을 넣으세요. 값을 비우고 다시 설치하면 새로 만듭니다.",),
            )
        return StepResult(StepStatus.OK, ".env가 있고 비밀 값이 채워져 있습니다.")

    async def apply(self) -> StepResult:
        """`.env`가 없으면 예시에서 만들고, 비어 있는 비밀 값만 새로 만들어 넣습니다."""
        # 1) 없으면 예시 파일에서 시작합니다.
        created = not self._env_path.is_file()
        source = self._example_path if created else self._env_path
        if not source.is_file():
            return StepResult(StepStatus.FAILED, f"{source.name}을 찾을 수 없습니다.")
        text = source.read_text(encoding=_ENCODING)

        # 2) 겹치는 토큰은 여기서 고치지 않습니다. 어느 쪽을 바꿀지 사용자가 정해야 합니다.
        repeated = repeated_tokens(text)
        if repeated:
            return await self.check()

        # 3) 처음 만들 때는 설치 방식에 맞는 값을 먼저 적습니다.
        if created and self._first_values is not None:
            text = set_values(text, self._first_values())

        # 4) 비어 있는 값만 만들어 넣습니다.
        missing = missing_secrets(text)
        new_values = {
            key: self._make_password() if key == DATABASE_PASSWORD_KEY else self._make_token()
            for key in missing
        }
        self._env_path.parent.mkdir(parents=True, exist_ok=True)
        self._env_path.write_text(fill_values(text, new_values), encoding=_ENCODING)

        made = ".env를 만들고 " if created else ""
        if not missing:
            return StepResult(StepStatus.DONE, ".env를 만들었습니다.")
        return StepResult(StepStatus.DONE, f"{made}값을 만들어 넣었습니다: {', '.join(missing)}")
