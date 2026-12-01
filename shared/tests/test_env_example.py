"""
@file test_env_example.py
@description .env.example이 설정 묶음과 같은 환경변수를 담고 있는지 확인합니다(PRE-06).
@module shared.tests.test_env_example
"""

import re

from pydantic_settings import BaseSettings

from shared.config import settings as settings_module
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import FridaySettings

_ENV_EXAMPLE = PROJECT_ROOT / ".env.example"
_GITIGNORE = PROJECT_ROOT / ".gitignore"

# "NAME=값" 줄과, 주석으로 꺼 둔 "# NAME=값" 줄을 모두 변수로 셉니다.
_VARIABLE_LINE = re.compile(r"^#?\s*(FRIDAY_[A-Z0-9_]+)=(.*)$")


def _settings_bundles() -> list[type[BaseSettings]]:
    """설정 모듈에 정의된 설정 묶음 가운데 환경변수 앞머리가 있는 것을 모읍니다."""
    bundles: list[type[BaseSettings]] = []
    for value in vars(settings_module).values():
        is_bundle = isinstance(value, type) and issubclass(value, FridaySettings)
        if is_bundle and value.model_config.get("env_prefix"):
            bundles.append(value)
    return bundles


def _expected_variables() -> set[str]:
    """설정 묶음이 읽는 환경변수 이름을 모두 만듭니다."""
    names: set[str] = set()
    for bundle in _settings_bundles():
        prefix = str(bundle.model_config.get("env_prefix"))
        names.update(f"{prefix}{field}".upper() for field in bundle.model_fields)
    return names


def _example_entries() -> dict[str, str]:
    """.env.example에 적힌 변수 이름과 값을 읽습니다."""
    entries: dict[str, str] = {}
    for line in _ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = _VARIABLE_LINE.match(line.strip())
        if match is not None:
            entries[match.group(1)] = match.group(2)
    return entries


def test_env_example_lists_every_setting() -> None:
    assert set(_example_entries()) == _expected_variables()


def test_env_example_holds_no_secret_values() -> None:
    entries = _example_entries()
    secret_names = [name for name in entries if name.endswith(("_TOKEN", "_PASSWORD"))]

    assert secret_names
    for name in secret_names:
        assert entries[name] == "", f"{name}에 값이 적혀 있습니다"


def test_env_file_is_ignored_by_git() -> None:
    ignored = _GITIGNORE.read_text(encoding="utf-8").splitlines()

    assert ".env" in ignored
    assert "!.env.example" in ignored
