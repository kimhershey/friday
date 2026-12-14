"""
@file test_paths.py
@description 데이터 폴더와 함께 설치된 런타임 폴더를 찾는 규칙을 확인합니다(CMN-CFG-01).
@module shared.tests.test_paths
"""

import sys
from pathlib import Path

import pytest

from shared.config import paths
from shared.config.paths import (
    DATA_DIR_VARIABLE,
    PROJECT_ROOT,
    RUNTIME_DIR_VARIABLE,
    bundled_directory,
    bundled_program,
    data_root,
    prefer_bundled_program,
    resolve_project_path,
    runtime_root,
)


def _runtime(tmp_path: Path, program: str = "pgsql/bin/pg_dump") -> dict[str, str]:
    """프로그램 하나가 놓인 런타임 폴더를 만들고, 그곳을 가리키는 환경변수를 줍니다."""
    target = tmp_path / "runtime" / program
    target.parent.mkdir(parents=True)
    target.write_text("", encoding="utf-8")
    return {RUNTIME_DIR_VARIABLE: str(tmp_path / "runtime")}


def test_data_root_is_the_repository_when_nothing_is_set() -> None:
    assert data_root({}) == PROJECT_ROOT
    assert data_root({DATA_DIR_VARIABLE: "  "}) == PROJECT_ROOT


def test_data_root_follows_the_environment_variable(tmp_path: Path) -> None:
    assert data_root({DATA_DIR_VARIABLE: str(tmp_path)}) == tmp_path.resolve()


def test_relative_settings_resolve_under_the_data_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paths, "DATA_ROOT", tmp_path)

    assert resolve_project_path(Path("var/logs")) == (tmp_path / "var" / "logs").resolve()
    # 절대 위치는 그대로 둡니다.
    assert resolve_project_path(tmp_path / "elsewhere") == tmp_path / "elsewhere"


def test_runtime_root_is_missing_without_the_environment_variable() -> None:
    assert runtime_root({}) is None
    assert bundled_directory("pgsql/bin", {}) is None
    assert bundled_program("pgsql/bin", "pg_dump", {}) is None


def test_bundled_program_is_found_in_the_runtime_folder(tmp_path: Path) -> None:
    environment = _runtime(tmp_path)

    assert bundled_directory("pgsql/bin", environment) == tmp_path / "runtime" / "pgsql" / "bin"
    found = bundled_program("pgsql/bin", "pg_dump", environment)
    assert found == tmp_path / "runtime" / "pgsql" / "bin" / "pg_dump"
    # 놓이지 않은 프로그램과 폴더는 찾지 못합니다.
    assert bundled_program("pgsql/bin", "pg_restore", environment) is None
    assert bundled_program("llama", "llama-server", environment) is None


def test_windows_program_name_is_found_with_its_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    environment = _runtime(tmp_path, "node/node.exe")
    monkeypatch.setattr(sys, "platform", "win32")

    assert bundled_program("node", "node", environment) == tmp_path / "runtime/node/node.exe"


def test_bare_program_name_prefers_the_bundled_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    environment = _runtime(tmp_path)
    monkeypatch.setenv(RUNTIME_DIR_VARIABLE, environment[RUNTIME_DIR_VARIABLE])
    bundled = str(tmp_path / "runtime" / "pgsql" / "bin" / "pg_dump")

    assert prefer_bundled_program("pgsql/bin", "pg_dump") == bundled
    # 함께 설치되지 않은 프로그램은 이름 그대로 두어 PATH에서 찾게 합니다.
    assert prefer_bundled_program("pgsql/bin", "pg_restore") == "pg_restore"
    # 위치를 직접 적은 값은 사용자가 고른 것이므로 바꾸지 않습니다.
    chosen = str(tmp_path / "other" / "pg_dump")
    assert prefer_bundled_program("pgsql/bin", chosen) == chosen


def test_bare_program_name_stays_without_a_runtime_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(RUNTIME_DIR_VARIABLE, raising=False)

    assert prefer_bundled_program("pgsql/bin", "pg_dump") == "pg_dump"
