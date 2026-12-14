"""
@file test_env_setup.py
@description `.env`를 만들고 비밀 값을 채우는 계산과 단계를 확인합니다(DEP-INST-01).
@module deploy.tests.test_env_setup
"""

from itertools import count
from pathlib import Path

from pydantic import SecretStr

from deploy.env_file import (
    SECRET_KEYS,
    SERVICE_TOKEN_KEYS,
    fill_values,
    missing_secrets,
    read_values,
    repeated_tokens,
    set_values,
)
from deploy.step import StepStatus
from deploy.steps.env_setup import EnvFileStep
from shared.config import settings as settings_module
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import FridaySettings

_EXAMPLE = """# DB
FRIDAY_DB_HOST=127.0.0.1
FRIDAY_DB_PASSWORD=
# 토큰
FRIDAY_IF02_WEB_BACKEND_TOKEN=
FRIDAY_IF03_AGENT_BACKEND_TOKEN=
FRIDAY_IF08_SCHEDULER_AGENT_TOKEN=
# FRIDAY_ENGINE_LLAMA_SERVER_PATH=
"""


def _step(folder: Path) -> EnvFileStep:
    numbers = count(1)
    return EnvFileStep(
        env_path=folder / ".env",
        example_path=folder / ".env.example",
        make_token=lambda: f"token-{next(numbers)}",
        make_password=lambda: "made-password",
    )


def test_secret_keys_cover_every_required_secret_setting() -> None:
    # 설정 묶음에서 값이 꼭 있어야 하는 비밀 값은 모두 설치가 만들어 넣습니다.
    required: set[str] = set()
    for value in vars(settings_module).values():
        is_bundle = isinstance(value, type) and issubclass(value, FridaySettings)
        prefix = value.model_config.get("env_prefix") if is_bundle else None
        if not prefix:
            continue
        for name, field in value.model_fields.items():
            if field.annotation is SecretStr and field.is_required():
                required.add(f"{prefix}{name}".upper())

    assert required == set(SECRET_KEYS)


def test_the_real_example_file_leaves_every_secret_to_the_installer() -> None:
    text = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")

    assert missing_secrets(text) == list(SECRET_KEYS)


def test_fill_keeps_comments_and_existing_values() -> None:
    text = _EXAMPLE.replace("FRIDAY_DB_PASSWORD=", "FRIDAY_DB_PASSWORD=kept")

    filled = fill_values(text, {"FRIDAY_DB_PASSWORD": "new", "FRIDAY_IF02_WEB_BACKEND_TOKEN": "t"})

    values = read_values(filled)
    assert values["FRIDAY_DB_PASSWORD"] == "kept"
    assert values["FRIDAY_IF02_WEB_BACKEND_TOKEN"] == "t"
    assert "# 토큰" in filled
    assert "# FRIDAY_ENGINE_LLAMA_SERVER_PATH=" in filled
    assert filled.splitlines()[0] == "# DB"


def test_fill_appends_a_variable_the_file_does_not_have() -> None:
    filled = fill_values("FRIDAY_DB_HOST=127.0.0.1\n", {"FRIDAY_DB_PASSWORD": "new"})

    assert filled == "FRIDAY_DB_HOST=127.0.0.1\nFRIDAY_DB_PASSWORD=new\n"


def test_tokens_shared_between_links_are_found() -> None:
    text = fill_values(_EXAMPLE, dict.fromkeys(SERVICE_TOKEN_KEYS[:2], "same"))

    assert repeated_tokens(text) == list(SERVICE_TOKEN_KEYS[:2])


async def test_install_creates_the_file_and_fills_distinct_secrets(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(_EXAMPLE, encoding="utf-8")
    step = _step(tmp_path)
    assert (await step.check()).status is StepStatus.ACTION

    result = await step.apply()

    assert result.status is StepStatus.DONE
    values = read_values((tmp_path / ".env").read_text(encoding="utf-8"))
    assert values["FRIDAY_DB_PASSWORD"] == "made-password"
    tokens = [values[key] for key in SERVICE_TOKEN_KEYS]
    assert len(set(tokens)) == len(tokens)
    assert (await step.check()).status is StepStatus.OK
    # 만든 값은 결과의 글에 나오지 않습니다.
    assert "made-password" not in result.detail
    assert not any(token in result.detail for token in tokens)


async def test_install_does_not_change_values_already_set(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(_EXAMPLE, encoding="utf-8")
    existing = _EXAMPLE.replace("FRIDAY_DB_PASSWORD=", "FRIDAY_DB_PASSWORD=mine")
    (tmp_path / ".env").write_text(existing, encoding="utf-8")

    result = await _step(tmp_path).apply()

    assert result.status is StepStatus.DONE
    values = read_values((tmp_path / ".env").read_text(encoding="utf-8"))
    assert values["FRIDAY_DB_PASSWORD"] == "mine"
    assert values["FRIDAY_IF02_WEB_BACKEND_TOKEN"] == "token-1"


async def test_repeated_tokens_are_left_for_the_user(tmp_path: Path) -> None:
    text = fill_values(_EXAMPLE, dict.fromkeys(SECRET_KEYS, "same"))
    (tmp_path / ".env").write_text(text, encoding="utf-8")

    result = await _step(tmp_path).apply()

    assert result.status is StepStatus.ACTION
    assert (tmp_path / ".env").read_text(encoding="utf-8") == text


def test_set_values_replaces_existing_lines_and_appends_new_ones() -> None:
    changed = set_values(_EXAMPLE, {"FRIDAY_DB_HOST": "localhost", "FRIDAY_ENV": "production"})

    values = read_values(changed)
    assert values["FRIDAY_DB_HOST"] == "localhost"
    assert values["FRIDAY_ENV"] == "production"
    # 주석과 다른 줄은 그대로입니다.
    assert "# DB" in changed
    assert "# FRIDAY_ENGINE_LLAMA_SERVER_PATH=" in changed


async def test_first_values_are_written_only_when_the_env_file_is_created(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(_EXAMPLE, encoding="utf-8")
    data_dir = tmp_path / "data"
    step = EnvFileStep(
        env_path=data_dir / ".env",
        example_path=tmp_path / ".env.example",
        make_token=lambda: "token",
        make_password=lambda: "made-password",
        first_values=lambda: {"FRIDAY_DB_PORT": "55432", "FRIDAY_DB_HOST": "localhost"},
    )

    # 1) 처음 만들 때는 데이터 폴더도 만들고, 설치 방식에 맞는 값을 적습니다.
    result = await step.apply()

    assert result.status is StepStatus.DONE
    values = read_values((data_dir / ".env").read_text(encoding="utf-8"))
    assert values["FRIDAY_DB_PORT"] == "55432"
    assert values["FRIDAY_DB_HOST"] == "localhost"
    assert values["FRIDAY_DB_PASSWORD"] == "made-password"

    # 2) 이미 있는 .env의 값은 사용자가 고쳤을 수 있으므로 다시 적지 않습니다.
    edited = (data_dir / ".env").read_text(encoding="utf-8").replace("55432", "55440")
    (data_dir / ".env").write_text(edited.replace("made-password", ""), encoding="utf-8")

    await step.apply()

    values = read_values((data_dir / ".env").read_text(encoding="utf-8"))
    assert values["FRIDAY_DB_PORT"] == "55440"
