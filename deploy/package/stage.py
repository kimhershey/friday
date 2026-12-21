"""
@file stage.py
@description 설치 파일 만들기 — 프라이데이의 코드, 웹 화면의 빌드, Python과 의존성, Node.js를 런타임 패키지의 폴더에 모읍니다.
@module deploy.package.stage

코드는 Git이 추적하는 파일만 옮깁니다. `.env`, `var/`, 편집기의 파일처럼 이 PC에만 있는 것은 담기지 않습니다.
"""

import shutil
import sys
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath

from deploy.package.context import BuildContext
from deploy.package.download import PackageBuildError

# 설치된 프라이데이가 돌 때 쓰는 최상위 폴더와 파일.
APP_DIRECTORIES = (
    "agent",
    "backend",
    "deploy",
    "engines",
    "eval",
    "harness",
    "profiles",
    "scheduler",
    "shared",
)
APP_FILES = (".env.example", "LICENSE", "README.md")
# 빌드할 때만 쓰는 것과 시험은 담지 않습니다.
_EXCLUDED_PREFIXES = (
    PurePosixPath("deploy/package"),
    PurePosixPath("deploy/windows"),
)
_TESTS_FOLDER = "tests"
_ENV_EXAMPLE = ".env.example"
_ENV_PREFIX = ".env"

# 웹 화면: 빌드 결과와 운영에 쓰는 의존성만 담습니다.
_WEB_FILES = ("package.json", "package-lock.json", "next.config.ts")
_WEB_BUILD_FOLDER = ".next"
_WEB_BUILD_LEFT_OUT = ("cache", "dev", "trace")
_WEB_PUBLIC_FOLDER = "public"
_NO_TELEMETRY = {"NEXT_TELEMETRY_DISABLED": "1"}

PYTHON_VERSION = "3.12"
_PYTHON_INSTALL_VARIABLE = "UV_PYTHON_INSTALL_DIR"
# 쓰지 않는 표준 라이브러리의 부분과, 설치한 곳의 절대 위치가 박힌 실행 파일들.
_PYTHON_LEFT_OUT = (
    "Lib/test",
    "Lib/idlelib",
    "Lib/turtledemo",
    "Lib/tkinter",
    "tcl",
    "include",
    "libs",
    "Scripts",
)
_SMOKE_IMPORT = (
    "import alembic, asyncpg, fastapi, httpx, pydantic_settings, sherpa_onnx, sqlalchemy, uvicorn"
)


def is_app_file(path: PurePosixPath) -> bool:
    """
    Git이 추적하는 파일 하나를 설치된 프라이데이에 담을지 정합니다.

    @param path: 저장소 루트 기준의 위치
    @returns: 담으면 True
    """
    if str(path) in APP_FILES:
        return True
    if path.parts[0] not in APP_DIRECTORIES:
        return False
    if _TESTS_FOLDER in path.parts:
        return False
    return not any(path.is_relative_to(prefix) for prefix in _EXCLUDED_PREFIXES)


def find_local_settings(root: Path) -> list[Path]:
    """
    모은 폴더에 이 PC의 설정 파일(`.env`, `.env.local` 등)이 섞였는지 찾습니다.

    @param root: 살필 폴더
    @returns: 찾은 파일. 예시 파일(`.env.example`)은 빼고 셉니다.
    """
    return sorted(
        path
        for path in root.rglob(f"{_ENV_PREFIX}*")
        if path.is_file() and path.name != _ENV_EXAMPLE
    )


async def stage_app(context: BuildContext) -> None:
    """
    프라이데이의 코드를 옮깁니다. Git이 추적하는 파일만 옮깁니다.

    @param context: 빌드의 환경
    @raises PackageBuildError: 이 PC의 설정 파일이 섞였을 때
    """
    git = context.require_program("git")
    listing = await context.run([git, "ls-files", "-z"], cwd=context.repo_root)
    tracked = [PurePosixPath(name) for name in listing.split("\0") if name]

    count = 0
    for relative in tracked:
        if not is_app_file(relative):
            continue
        source = context.repo_root / Path(*relative.parts)
        target = context.layout.app / Path(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        count += 1

    # 비밀 값이 든 파일이 공개되는 설치 파일에 들어가면 안 됩니다(규칙 8).
    leaked = find_local_settings(context.layout.app)
    if leaked:
        names = ", ".join(str(path.relative_to(context.layout.app)) for path in leaked)
        raise PackageBuildError(f"설정 파일이 섞였습니다: {names}")
    context.say(f"코드 {count}개 파일을 옮겼습니다.")


async def stage_web(context: BuildContext) -> None:
    """
    웹 화면을 빌드해 빌드 결과와 운영에 쓰는 의존성만 옮깁니다.

    @param context: 빌드의 환경
    """
    npm = context.require_program("npm")
    source = context.repo_root / "web"
    target = context.layout.web

    # 1) 저장소에서 빌드합니다.
    await context.run([npm, "ci", "--no-audit", "--no-fund"], cwd=source, env=_NO_TELEMETRY)
    await context.run([npm, "run", "build"], cwd=source, env=_NO_TELEMETRY)

    # 2) 빌드 결과와 설정 파일을 옮깁니다. 빌드할 때의 캐시는 두고 갑니다.
    target.mkdir(parents=True, exist_ok=True)
    for name in _WEB_FILES:
        shutil.copy2(source / name, target / name)
    shutil.copytree(
        source / _WEB_BUILD_FOLDER,
        target / _WEB_BUILD_FOLDER,
        ignore=_ignore_top_level(source / _WEB_BUILD_FOLDER, _WEB_BUILD_LEFT_OUT),
    )
    if (source / _WEB_PUBLIC_FOLDER).is_dir():
        shutil.copytree(source / _WEB_PUBLIC_FOLDER, target / _WEB_PUBLIC_FOLDER)

    # 3) 옮긴 곳에 운영에 쓰는 의존성만 설치합니다(개발 도구는 뺍니다).
    await context.run(
        [npm, "ci", "--omit=dev", "--no-audit", "--no-fund"], cwd=target, env=_NO_TELEMETRY
    )
    context.say("웹 화면을 빌드해 옮겼습니다.")


def _ignore_top_level(root: Path, names: Iterable[str]) -> Callable[[str, list[str]], set[str]]:
    """폴더의 맨 위에서만 그 이름들을 빼는 `copytree`의 거름 함수를 만듭니다."""
    left_out = set(names)

    def _ignore(folder: str, entries: list[str]) -> set[str]:
        if Path(folder) != root:
            return set()
        return left_out.intersection(entries)

    return _ignore


def find_python_program(folder: Path) -> Path | None:
    """
    Python이 설치된 폴더에서 실행 파일을 찾습니다.

    @param folder: Python이 설치된 폴더
    @returns: 실행 파일의 위치. 없으면 None
    """
    for candidate in (folder / "python.exe", folder / "bin" / "python3"):
        if candidate.is_file():
            return candidate
    return None


def _find_python_install(install_dir: Path) -> Path:
    """uv가 받아 둔 Python 가운데 실제 폴더 하나를 고릅니다. 판 번호만 가리키는 연결(링크)은 건너뜁니다."""
    for candidate in sorted(install_dir.iterdir()):
        is_link = candidate.is_symlink() or candidate.is_junction()
        if candidate.is_dir() and not is_link and find_python_program(candidate) is not None:
            return candidate
    raise PackageBuildError(f"uv가 받은 Python을 찾지 못했습니다: {install_dir}")


async def stage_python(context: BuildContext) -> None:
    """
    옮겨 놓아도 도는 Python을 받아 옮기고, 잠가 둔 의존성(`uv.lock`)을 그 안에 설치합니다.

    @param context: 빌드의 환경
    """
    uv = context.require_program("uv")
    target = context.layout.python

    # 1) uv가 주는 Python(어느 폴더에 두어도 도는 빌드)을 이 빌드만의 폴더에 받습니다.
    install_dir = context.work_dir / "uv-python"
    install_environment = {_PYTHON_INSTALL_VARIABLE: str(install_dir)}
    await context.run([uv, "python", "install", PYTHON_VERSION], env=install_environment)
    shutil.copytree(_find_python_install(install_dir), target, symlinks=True)
    python = find_python_program(target)
    if python is None:
        raise PackageBuildError(f"옮긴 Python의 실행 파일을 찾지 못했습니다: {target}")

    # 2) 잠가 둔 판 그대로, 체크섬을 확인하며 설치합니다. 개발 도구는 뺍니다.
    requirements = context.work_dir / "requirements.txt"
    await context.run(
        [
            uv,
            "export",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--format",
            "requirements-txt",
            "--output-file",
            str(requirements),
        ],
        cwd=context.repo_root,
    )
    await context.run(
        [
            uv,
            "pip",
            "install",
            "--python",
            str(python),
            "--break-system-packages",
            "--require-hashes",
            "--requirement",
            str(requirements),
        ]
    )

    # 3) 쓰지 않는 부분을 덜어 냅니다.
    for name in _PYTHON_LEFT_OUT:
        shutil.rmtree(target / Path(*PurePosixPath(name).parts), ignore_errors=True)

    # 4) 의존성이 실제로 들어갔는지 불러와 봅니다.
    await context.run([str(python), "-c", _SMOKE_IMPORT], cwd=context.layout.app)
    context.say("Python과 의존성을 옮겼습니다.")


async def compile_python(context: BuildContext) -> None:
    """
    Python 파일을 미리 번역해 둡니다. 처음 뜨는 시간이 줄고, 돌면서 설치 폴더에 파일을 만들지 않습니다.

    @param context: 빌드의 환경
    """
    python = find_python_program(context.layout.python)
    if python is None:
        raise PackageBuildError("옮긴 Python이 없어 미리 번역하지 못했습니다.")
    # 표준 라이브러리에는 일부러 문법이 틀린 시험 파일이 있어, 끝난 부호는 보지 않습니다.
    await context.runner.run(
        [
            str(python),
            "-m",
            "compileall",
            "-q",
            "-j",
            "0",
            str(context.layout.python),
            str(context.layout.app),
        ],
        timeout_seconds=1800.0,
    )
    context.say("Python 파일을 미리 번역했습니다.")


def _copy_node(program: str, target: Path) -> Path:
    """Node.js의 실행 파일과 곁의 라이선스를 옮기고, 옮긴 실행 파일의 위치를 돌려줍니다."""
    node = Path(program).resolve()
    target.mkdir(parents=True, exist_ok=True)
    copied = target / node.name
    shutil.copy2(node, copied)

    # 라이선스가 곁에 있으면 함께 옮깁니다(Windows의 Node.js는 실행 파일 옆에 둡니다).
    license_file = node.parent / "LICENSE"
    if license_file.is_file():
        shutil.copy2(license_file, target / "LICENSE")
    return copied


async def stage_node(context: BuildContext) -> None:
    """
    빌드에 쓴 Node.js의 실행 파일을 옮깁니다. 웹 서버가 이것으로 뜹니다.

    @param context: 빌드의 환경
    """
    node = _copy_node(context.require_program("node"), context.layout.node)
    version = await context.run([str(node), "--version"])
    context.say(f"Node.js {version.strip()}를 옮겼습니다.")


def is_windows() -> bool:
    """Windows에서 빌드하는지."""
    return sys.platform == "win32"
