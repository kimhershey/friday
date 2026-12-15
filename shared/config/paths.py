"""
@file paths.py
@description 설정(CMN-CFG-01) — 저장소 루트, 데이터 폴더, 함께 설치된 런타임 폴더의 위치 해석을 한 곳에서 맡습니다.
@module shared.config.paths

저장소를 받아 그대로 돌릴 때는 코드와 데이터(`.env`, `var/`)가 모두 저장소 루트에 있습니다.
설치 파일로 설치한 프라이데이는 실행 파일(`Friday.exe`)이 아래 환경변수로 위치를 알려 줍니다.

- `FRIDAY_DATA_DIR`: 데이터 폴더. `.env`와 `var/`(로그, Data Storage, 내장 DB)가 여기에 놓입니다.
  프로그램 폴더와 따로 두어, 새 판을 깔거나 지워도 데이터가 남습니다.
- `FRIDAY_RUNTIME_DIR`: 함께 설치된 런타임 폴더(Node.js, PostgreSQL, llama-server, 호출어 모델).
- `FRIDAY_LAUNCHER_PATH`: 실행 파일의 위치. 로그온하면 시작하는 작업이 이 파일을 띄웁니다.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

DATA_DIR_VARIABLE = "FRIDAY_DATA_DIR"
RUNTIME_DIR_VARIABLE = "FRIDAY_RUNTIME_DIR"
LAUNCHER_PATH_VARIABLE = "FRIDAY_LAUNCHER_PATH"

_WINDOWS_PROGRAM_SUFFIX = ".exe"

# 저장소 루트(코드가 놓인 곳). shared/config/paths.py에서 두 단계 위입니다.
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]


def _directory_from(environment: Mapping[str, str], variable: str) -> Path | None:
    """
    환경변수에 적힌 폴더를 읽습니다.

    @param environment: 환경변수
    @param variable: 환경변수의 이름
    @returns: 절대 위치. 비어 있으면 None
    """
    value = environment.get(variable, "").strip()
    if not value:
        return None
    return Path(value).expanduser().resolve()


def data_root(environment: Mapping[str, str] | None = None) -> Path:
    """
    데이터 폴더를 정합니다. 환경변수가 없으면 저장소 루트입니다.

    @param environment: 환경변수. 주지 않으면 이 프로세스의 것
    @returns: `.env`와 `var/`가 놓이는 폴더
    """
    source = os.environ if environment is None else environment
    return _directory_from(source, DATA_DIR_VARIABLE) or PROJECT_ROOT


def runtime_root(environment: Mapping[str, str] | None = None) -> Path | None:
    """
    함께 설치된 런타임 폴더를 찾습니다.

    @param environment: 환경변수. 주지 않으면 이 프로세스의 것
    @returns: 런타임 폴더. 저장소를 받아 그대로 돌릴 때처럼 없으면 None
    """
    source = os.environ if environment is None else environment
    return _directory_from(source, RUNTIME_DIR_VARIABLE)


# 데이터 폴더. 프로세스가 뜰 때 한 번 정합니다.
DATA_ROOT: Path = data_root()


def resolve_project_path(path: Path) -> Path:
    """
    환경변수로 받은 위치를 절대 위치로 바꿉니다.

    상대 위치는 실행한 디렉터리가 아니라 데이터 폴더(따로 정하지 않았으면 저장소 루트)를 기준으로 풀어,
    어느 실행 단위가 읽어도 같은 곳을 가리키게 합니다.

    @param path: 환경변수에서 읽은 위치(상대 또는 절대)
    @returns: 절대 위치
    """
    if path.is_absolute():
        return path
    return (DATA_ROOT / path).resolve()


def bundled_directory(folder: str, environment: Mapping[str, str] | None = None) -> Path | None:
    """
    함께 설치된 런타임 폴더 안의 폴더 하나를 찾습니다.

    @param folder: 런타임 폴더 기준의 위치(예: `pgsql/bin`)
    @param environment: 환경변수. 주지 않으면 이 프로세스의 것
    @returns: 폴더의 위치. 런타임 폴더가 없거나 그 폴더가 없으면 None
    """
    root = runtime_root(environment)
    if root is None:
        return None
    directory = root / folder
    return directory if directory.is_dir() else None


def bundled_program(
    folder: str, name: str, environment: Mapping[str, str] | None = None
) -> Path | None:
    """
    함께 설치된 런타임 폴더에서 프로그램을 찾습니다. Windows에서는 `.exe`를 붙인 이름도 찾습니다.

    @param folder: 런타임 폴더 기준의 위치(예: `pgsql/bin`)
    @param name: 프로그램의 이름(예: `pg_dump`)
    @param environment: 환경변수. 주지 않으면 이 프로세스의 것
    @returns: 프로그램의 위치. 없으면 None
    """
    directory = bundled_directory(folder, environment)
    if directory is None:
        return None
    candidates = [directory / name]
    if sys.platform == "win32" and not name.lower().endswith(_WINDOWS_PROGRAM_SUFFIX):
        candidates.insert(0, directory / f"{name}{_WINDOWS_PROGRAM_SUFFIX}")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def prefer_bundled_program(folder: str, configured: str) -> str:
    """
    이름만 적힌 프로그램은 함께 설치된 것이 있으면 그것을 고릅니다.

    위치를 직접 적은 값(폴더 구분 기호가 있는 값)은 사용자가 고른 것이므로 그대로 둡니다.

    @param folder: 런타임 폴더 기준의 위치(예: `pgsql/bin`)
    @param configured: 환경변수에서 읽은 프로그램의 이름이나 위치
    @returns: 함께 설치된 프로그램의 위치. 없거나 위치를 직접 적었으면 받은 값 그대로
    """
    is_bare_name = Path(configured).name == configured
    if not is_bare_name:
        return configured
    bundled = bundled_program(folder, configured)
    return configured if bundled is None else str(bundled)
