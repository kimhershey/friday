"""
@file vcruntime.py
@description 설치 파일 만들기 — Microsoft Visual C++ 런타임 라이브러리를 PostgreSQL과 llama-server의 곁에 둡니다.
@module deploy.package.vcruntime

PostgreSQL과 llama-server는 Visual C++ 런타임(vcruntime140.dll, msvcp140.dll 등)이 있어야 돕니다.
받는 PC에 깔려 있지 않을 수 있고, 따로 깔려면 관리자 권한이 필요하므로, Microsoft가 안내하는
"프로그램 폴더에 함께 두기" 방식으로 빌드하는 PC의 Visual Studio가 가진 재배포용 파일을 옮깁니다.
이미 곁에 같은 이름의 파일이 있으면 그것을 그대로 둡니다.
"""

import os
import shutil
from pathlib import Path

from deploy.package.context import BuildContext
from deploy.package.download import PackageBuildError
from deploy.package.stage import is_windows

_PROGRAM_FILES_VARIABLES = ("ProgramFiles(x86)", "ProgramFiles")
_VSWHERE = Path("Microsoft Visual Studio") / "Installer" / "vswhere.exe"
_REDIST_FOLDER = Path("VC") / "Redist" / "MSVC"
# 판 폴더 아래의 x64용 C/C++ 런타임 폴더(Microsoft.VC143.CRT 등).
_CRT_PATTERN = "*/x64/Microsoft.VC*.CRT"
_LIBRARY_PATTERN = "*.dll"


def choose_runtime_folder(redist_root: Path) -> Path | None:
    """
    Visual Studio의 재배포 폴더에서 가장 새 판의 x64용 런타임 폴더를 고릅니다.

    @param redist_root: `VC/Redist/MSVC` 폴더
    @returns: 런타임 라이브러리가 든 폴더. 없으면 None
    """
    candidates = [
        folder
        for folder in redist_root.glob(_CRT_PATTERN)
        if folder.is_dir() and any(folder.glob(_LIBRARY_PATTERN))
    ]
    if not candidates:
        return None
    return max(candidates, key=_version_of)


def _version_of(folder: Path) -> tuple[int, ...]:
    """런타임 폴더의 판 번호(`14.44.35112` 등)를 견줄 수 있는 꼴로 바꿉니다."""
    version_name = folder.parent.parent.name
    return tuple(int(part) for part in version_name.split(".") if part.isdigit())


def copy_missing_libraries(source: Path, target: Path) -> list[str]:
    """
    런타임 라이브러리 가운데 대상 폴더에 없는 것만 옮깁니다.

    @param source: 런타임 라이브러리가 든 폴더
    @param target: 프로그램이 든 폴더
    @returns: 옮긴 파일 이름
    """
    existing = {path.name.lower() for path in target.iterdir() if path.is_file()}
    copied: list[str] = []
    for library in sorted(source.glob(_LIBRARY_PATTERN)):
        if library.name.lower() in existing:
            continue
        shutil.copy2(library, target / library.name)
        copied.append(library.name)
    return copied


async def _find_redist_root(context: BuildContext) -> Path:
    """vswhere에게 Visual Studio의 위치를 물어 재배포 폴더를 찾습니다."""
    for variable in _PROGRAM_FILES_VARIABLES:
        base = os.environ.get(variable)
        if not base:
            continue
        vswhere = Path(base) / _VSWHERE
        if not vswhere.is_file():
            continue
        output = await context.run(
            [str(vswhere), "-latest", "-products", "*", "-property", "installationPath"]
        )
        installation = output.strip().splitlines()
        if installation:
            return Path(installation[0].strip()) / _REDIST_FOLDER
    raise PackageBuildError(
        "Visual Studio를 찾지 못해 Visual C++ 런타임을 담을 수 없습니다. "
        "Visual Studio(또는 Build Tools)의 C++ 구성 요소를 설치하세요."
    )


async def stage_vc_runtime(context: BuildContext) -> None:
    """
    Visual C++ 런타임을 PostgreSQL과 llama-server의 폴더에 둡니다. Windows에서만 합니다.

    @param context: 빌드의 환경
    @raises PackageBuildError: 재배포용 파일을 찾지 못했을 때
    """
    if not is_windows():
        context.say("Windows가 아니어서 Visual C++ 런타임은 건너뜁니다.")
        return

    redist_root = await _find_redist_root(context)
    source = choose_runtime_folder(redist_root)
    if source is None:
        raise PackageBuildError(f"Visual C++ 런타임의 재배포 폴더를 찾지 못했습니다: {redist_root}")

    # 프로그램이 실제로 든 폴더에만 둡니다(건너뛴 구성 요소의 폴더는 만들지 않습니다).
    targets = (context.layout.postgres / "bin", context.layout.llama)
    for target in targets:
        if not target.is_dir():
            continue
        copied = copy_missing_libraries(source, target)
        context.say(f"{target.name}: Visual C++ 런타임 {len(copied)}개를 두었습니다.")
