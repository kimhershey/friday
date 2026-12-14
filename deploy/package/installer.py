"""
@file installer.py
@description 설치 파일 만들기 — 모아 둔 런타임 패키지를 Inno Setup으로 설치 파일 하나로 묶습니다.
@module deploy.package.installer
"""

import os
from pathlib import Path

from deploy.package.context import BuildContext
from deploy.package.download import PackageBuildError, sha256_of
from deploy.package.launcher import file_version

_SCRIPT = Path("deploy") / "windows" / "installer" / "friday.iss"
_ICON = Path("deploy") / "windows" / "launcher" / "friday.ico"
_COMPILER_NAME = "ISCC"
_COMPILER_FILE = "ISCC.exe"
_INSTALL_FOLDERS = ("Inno Setup 7", "Inno Setup 6")
_PROGRAM_FILES_VARIABLES = ("ProgramFiles(x86)", "ProgramFiles")
INSTALLER_PREFIX = "FridaySetup"
_CHECKSUM_SUFFIX = ".sha256"


def installer_name(version: str) -> str:
    """
    설치 파일의 이름을 만듭니다.

    @param version: 판 번호
    @returns: 파일 이름(예: `FridaySetup-0.1.0.exe`)
    """
    return f"{INSTALLER_PREFIX}-{version}.exe"


def _find_compiler(context: BuildContext) -> str:
    """Inno Setup의 명령줄 컴파일러를 PATH와 기본 설치 폴더에서 찾습니다."""
    on_path = context.runner.find(_COMPILER_NAME)
    if on_path is not None:
        return on_path
    for variable in _PROGRAM_FILES_VARIABLES:
        base = os.environ.get(variable)
        if not base:
            continue
        for folder in _INSTALL_FOLDERS:
            candidate = Path(base) / folder / _COMPILER_FILE
            if candidate.is_file():
                return str(candidate)
    raise PackageBuildError(
        "Inno Setup의 컴파일러(ISCC.exe)를 찾지 못했습니다. Inno Setup을 설치하세요."
    )


async def build_installer(context: BuildContext) -> Path:
    """
    설치 파일을 만들고, 받은 사람이 견줄 수 있게 체크섬 파일을 곁에 둡니다.

    @param context: 빌드의 환경
    @returns: 설치 파일의 위치
    @raises PackageBuildError: 설치 파일이 만들어지지 않았을 때
    """
    compiler = _find_compiler(context)
    output_dir = context.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1) 판 번호와 위치를 넘겨 컴파일합니다. 스크립트에는 위치를 적어 두지 않습니다.
    await context.run(
        [
            compiler,
            "/Qp",
            f"/DAppVersion={context.version}",
            f"/DFileVersion={file_version(context.version)}",
            f"/DSourceDir={context.layout.root.resolve()}",
            f"/DOutputDir={output_dir}",
            f"/DIconFile={(context.repo_root / _ICON).resolve()}",
            str(context.repo_root / _SCRIPT),
        ]
    )
    installer = output_dir / installer_name(context.version)
    if not installer.is_file():
        raise PackageBuildError(f"설치 파일이 만들어지지 않았습니다: {installer}")

    # 2) 체크섬 파일(sha256sum이 읽는 꼴)
    checksum = sha256_of(installer)
    checksum_file = installer.with_name(f"{installer.name}{_CHECKSUM_SUFFIX}")
    checksum_file.write_text(f"{checksum}  {installer.name}\n", encoding="utf-8")
    size_mb = installer.stat().st_size / (1024 * 1024)
    context.say(f"설치 파일을 만들었습니다: {installer.name} ({size_mb:.0f}MB)")
    return installer
