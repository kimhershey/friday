"""
@file test_dependency_rules.py
@description 설계안의 의존 규칙을 코드의 import로 확인합니다.
@module tests.architecture.test_dependency_rules

확인하는 규칙:
1. 실행 프로그램(백엔드, 작업 실행기, 호스트 에이전트, 음성 엔진 서버)은 서로를 import하지 않습니다.
   서로는 통신으로만 만납니다.
2. 호스트 에이전트와 음성 엔진 서버는 DB를 쓰지 않습니다.
3. 공용 기반(shared)은 실행 프로그램을 import하지 않습니다.
4. 백엔드의 router는 DB 처리와 저장소를 직접 쓰지 않습니다(router → service → repository/adapter).
5. 새 파이썬 파일의 맨 위에는 파일 헤더 주석이 있습니다.
6. 하네스(harness)와 평가 하네스(eval)는 DB를 쓰지 않습니다. 저장은 인터페이스로 넘겨받습니다.
7. 하네스는 평가 하네스를 import하지 않습니다(평가 하네스가 하네스를 가져다 씁니다).
8. 설치 도구(deploy)는 공용 기반만 가져다 쓰고, 실행 프로그램과 라이브러리는 설치 도구를 import하지 않습니다.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

from shared.config.paths import PROJECT_ROOT

_PROGRAMS = ("backend", "scheduler", "agent", "engines")
_LIBRARIES = ("shared", "harness", "eval")
_NO_DATABASE = ("agent", "engines", "harness", "eval")
_DATABASE_MODULES = ("shared.db", "sqlalchemy", "asyncpg", "alembic")
_ROUTER_FORBIDDEN = ("sqlalchemy", "asyncpg", "shared.db", "backend.app.repositories")
_HEADER_TAGS = ("@file", "@description", "@module")
_SKIPPED_DIRECTORIES = {".venv", "node_modules", "__pycache__", "web", "var", ".git"}


def _python_files(top_level: str) -> Iterator[Path]:
    """최상위 디렉터리 하나의 파이썬 파일을 모두 내줍니다."""
    root = PROJECT_ROOT / top_level
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*.py")):
        if _SKIPPED_DIRECTORIES.isdisjoint(path.relative_to(PROJECT_ROOT).parts):
            yield path


def _imported_modules(path: Path) -> set[str]:
    """파일이 import하는 모듈의 전체 이름을 모읍니다."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            modules.add(node.module)
            # `from shared import db`처럼 하위 모듈을 이름으로 가져오는 경우도 잡습니다.
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def _uses(module: str, package: str) -> bool:
    """모듈이 패키지 자신이거나 그 안에 있는지 봅니다."""
    return module == package or module.startswith(f"{package}.")


def _violations(top_level: str, forbidden: tuple[str, ...]) -> list[str]:
    """최상위 디렉터리 안에서 금지된 패키지를 import한 곳을 찾습니다."""
    found: list[str] = []
    for path in _python_files(top_level):
        for module in sorted(_imported_modules(path)):
            if any(_uses(module, package) for package in forbidden):
                found.append(f"{path.relative_to(PROJECT_ROOT)} → {module}")
    return found


@pytest.mark.parametrize("program", _PROGRAMS)
def test_programs_do_not_import_each_other(program: str) -> None:
    others = tuple(other for other in _PROGRAMS if other != program)

    assert _violations(program, others) == []


@pytest.mark.parametrize("program", _NO_DATABASE)
def test_units_without_database_account_do_not_use_database(program: str) -> None:
    assert _violations(program, _DATABASE_MODULES) == []


@pytest.mark.parametrize("library", _LIBRARIES)
def test_libraries_do_not_import_programs(library: str) -> None:
    assert _violations(library, _PROGRAMS) == []


def test_shared_and_harness_do_not_import_upper_libraries() -> None:
    assert _violations("shared", ("harness", "eval")) == []
    assert _violations("harness", ("eval",)) == []


def test_install_tool_stands_apart_from_the_programs() -> None:
    assert _violations("deploy", (*_PROGRAMS, "harness", "eval")) == []
    for top_level in (*_PROGRAMS, *_LIBRARIES):
        assert _violations(top_level, ("deploy",)) == []


def test_routers_do_not_touch_database_or_repositories() -> None:
    assert _violations("backend/app/routers", _ROUTER_FORBIDDEN) == []


def test_rules_catch_a_violation(tmp_path: Path) -> None:
    """규칙 검사 자체가 위반을 잡아내는지 확인합니다."""
    sample = tmp_path / "sample.py"
    sample.write_text("from shared.db import engine\nimport backend.app\n", encoding="utf-8")

    modules = _imported_modules(sample)

    assert any(_uses(module, "shared.db") for module in modules)
    assert any(_uses(module, "backend") for module in modules)
    assert not any(_uses(module, "scheduler") for module in modules)


def test_python_files_start_with_file_header() -> None:
    missing: list[str] = []
    for top_level in (*_PROGRAMS, *_LIBRARIES, "deploy", "tests", "scripts"):
        for path in _python_files(top_level):
            if "versions" in path.parts:
                # 마이그레이션 파일은 Alembic 양식을 따릅니다.
                continue
            docstring = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))
            has_header = docstring is not None and all(tag in docstring for tag in _HEADER_TAGS)
            if not has_header:
                missing.append(str(path.relative_to(PROJECT_ROOT)))

    assert missing == []
