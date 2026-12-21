"""
@file __main__.py
@description 설치 파일 만들기의 명령줄 진입점입니다. 런타임 패키지를 모으고 설치 파일로 묶습니다.
@module deploy.package.__main__

저장소 루트에서 부릅니다. Windows에서 돌려야 설치 파일까지 만들어집니다(GitHub Actions의 package 워크플로).
    uv run python -m deploy.package                       판 번호는 pyproject.toml의 것
    uv run python -m deploy.package --version 0.2.0
    uv run python -m deploy.package --skip llama,installer
    uv run python -m deploy.package --only launcher,installer   모아 둔 폴더를 지우지 않고 그 단계만

만드는 것:
    build/package/Friday/              런타임 패키지(설치하면 설치 폴더가 되는 모양)
    dist/FridaySetup-<판>.exe          설치 파일
    dist/FridaySetup-<판>.exe.sha256   체크섬

끝난 부호: 0은 성공, 1은 실패.
"""

import argparse
import asyncio
import shutil
import sys
import tomllib
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from deploy.package.bundled import (
    stage_llama,
    stage_postgres,
    stage_tts_model,
    stage_wake_model,
)
from deploy.package.context import BuildContext
from deploy.package.download import PackageBuildError
from deploy.package.installer import build_installer
from deploy.package.launcher import build_launchers
from deploy.package.layout import PackageLayout
from deploy.package.notices import stage_licenses
from deploy.package.stage import (
    compile_python,
    find_python_program,
    stage_app,
    stage_node,
    stage_python,
    stage_web,
)
from deploy.package.vcruntime import stage_vc_runtime
from shared.config.paths import PROJECT_ROOT
from shared.system.commands import SubprocessRunner

_PACKAGE_FOLDER = "Friday"
_DEFAULT_WORK_DIR = Path("build") / "package"
_DEFAULT_OUTPUT_DIR = Path("dist")
_VERSION_FILE = "version.txt"
_UNKNOWN = "unknown"
_EXIT_FAILED = 1

Part = Callable[[BuildContext], Awaitable[object]]


async def _licenses(context: BuildContext) -> None:
    """함께 담은 Node.js와 Python의 판을 읽어 라이선스 목록을 만듭니다."""
    node_version = _UNKNOWN
    node = context.runner.find("node")
    if node is not None:
        node_version = (await context.run([node, "--version"])).strip().removeprefix("v")

    python_version = _UNKNOWN
    python = find_python_program(context.layout.python)
    if python is not None:
        probe = "import platform; print(platform.python_version())"
        python_version = (await context.run([str(python), "-c", probe])).strip()
    await stage_licenses(context, node_version=node_version, python_version=python_version)


async def _version_file(context: BuildContext) -> None:
    """어느 판의 어느 커밋으로 만들었는지 런타임 패키지에 적어 둡니다."""
    git = context.require_program("git")
    commit = (await context.run([git, "rev-parse", "HEAD"], cwd=context.repo_root)).strip()
    context.layout.root.mkdir(parents=True, exist_ok=True)
    (context.layout.root / _VERSION_FILE).write_text(
        f"FRIDAY {context.version}\ncommit {commit}\n", encoding="utf-8"
    )


# 하는 순서대로. 이름은 --skip과 --only에 적는 이름입니다.
PARTS: tuple[tuple[str, Part], ...] = (
    ("app", stage_app),
    ("web", stage_web),
    ("python", stage_python),
    ("node", stage_node),
    ("postgres", stage_postgres),
    ("llama", stage_llama),
    ("wake-model", stage_wake_model),
    ("tts-model", stage_tts_model),
    ("vcruntime", stage_vc_runtime),
    ("launcher", build_launchers),
    ("licenses", _licenses),
    ("version", _version_file),
    ("compile", compile_python),
    ("installer", build_installer),
)
PART_NAMES = tuple(name for name, _ in PARTS)


def read_project_version(repo_root: Path) -> str:
    """
    pyproject.toml의 판 번호를 읽습니다.

    @param repo_root: 저장소 루트
    @returns: 판 번호
    """
    with (repo_root / "pyproject.toml").open("rb") as stream:
        return str(tomllib.load(stream)["project"]["version"])


def choose_parts(*, skip: Sequence[str], only: Sequence[str]) -> list[str]:
    """
    돌릴 단계를 하는 순서대로 고릅니다.

    @param skip: 건너뛸 단계의 이름
    @param only: 이것만 돌릴 단계의 이름. 비어 있으면 모두
    @returns: 돌릴 단계의 이름
    @raises PackageBuildError: 모르는 이름이 있을 때
    """
    unknown = sorted((set(skip) | set(only)) - set(PART_NAMES))
    if unknown:
        raise PackageBuildError(
            f"모르는 단계입니다: {', '.join(unknown)}. 단계: {', '.join(PART_NAMES)}"
        )
    return [name for name in PART_NAMES if name not in skip and (not only or name in only)]


def _split(value: str) -> list[str]:
    """쉼표로 이은 이름을 나눕니다."""
    return [item.strip() for item in value.split(",") if item.strip()]


def _say(message: str) -> None:
    """진행을 한 줄 보입니다."""
    sys.stdout.write(f"{message}\n")
    sys.stdout.flush()


def _parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m deploy.package", description="프라이데이의 런타임 패키지와 설치 파일 만들기"
    )
    parser.add_argument("--version", default=None, help="판 번호. 주지 않으면 pyproject.toml의 것")
    parser.add_argument(
        "--work", type=Path, default=_DEFAULT_WORK_DIR, help="중간 산출물을 둘 폴더"
    )
    parser.add_argument(
        "--output", type=Path, default=_DEFAULT_OUTPUT_DIR, help="설치 파일을 둘 폴더"
    )
    parser.add_argument("--skip", default="", help="건너뛸 단계(쉼표로 이음)")
    parser.add_argument(
        "--only", default="", help="이 단계만 돌립니다(쉼표로 이음). 모아 둔 폴더를 지우지 않습니다"
    )
    return parser.parse_args(argv)


async def _build(context: BuildContext, names: Sequence[str]) -> None:
    """고른 단계를 순서대로 돌립니다."""
    parts = dict(PARTS)
    for name in names:
        context.say(f"== {name}")
        await parts[name](context)


def main(argv: Sequence[str] | None = None) -> int:
    """
    명령줄 진입점.

    @returns: 끝난 부호. 0은 성공, 1은 실패
    """
    arguments = _parse_arguments(sys.argv[1:] if argv is None else argv)
    only = _split(arguments.only)
    try:
        names = choose_parts(skip=_split(arguments.skip), only=only)
    except PackageBuildError as error:
        _say(str(error))
        return _EXIT_FAILED

    work_dir = (PROJECT_ROOT / arguments.work).resolve()
    layout = PackageLayout(root=work_dir / _PACKAGE_FOLDER)
    context = BuildContext(
        repo_root=PROJECT_ROOT,
        layout=layout,
        work_dir=work_dir,
        output_dir=(PROJECT_ROOT / arguments.output).resolve(),
        version=arguments.version or read_project_version(PROJECT_ROOT),
        runner=SubprocessRunner(),
        say=_say,
    )

    # 처음부터 만들 때는 지난 빌드의 파일이 섞이지 않게 모아 둔 폴더를 비웁니다.
    if not only and layout.root.exists():
        shutil.rmtree(layout.root)

    try:
        asyncio.run(_build(context, names))
    except PackageBuildError as error:
        _say(f"\n실패: {error}")
        return _EXIT_FAILED
    _say(f"\n끝났습니다. 런타임 패키지: {layout.root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
