"""
@file launcher.py
@description 설치 파일 만들기 — 실행 파일(Friday.exe)과 명령줄 도구(friday-cli.exe)를 C# 소스에서 빌드합니다.
@module deploy.package.launcher

Windows에 들어 있는 .NET Framework 4의 컴파일러(csc.exe)를 씁니다. 빌드 도구를 따로 깔지 않아도 되고,
만든 실행 파일은 Windows 11에 들어 있는 .NET Framework로 돕니다.
"""

import os
from pathlib import Path

from deploy.package.context import BuildContext
from deploy.package.download import PackageBuildError
from deploy.package.layout import CLI_LAUNCHER, GUI_LAUNCHER
from deploy.package.stage import is_windows

_SOURCE_FOLDER = Path("deploy") / "windows" / "launcher"
_SOURCE_NAME = "Launcher.cs"
_ICON_NAME = "friday.ico"
_VERSION_SOURCE_NAME = "Version.cs"
_FRAMEWORK_COMPILER = Path("Microsoft.NET") / "Framework64" / "v4.0.30319" / "csc.exe"
_WINDOWS_FOLDER_VARIABLE = "WINDIR"
# Linux에서 문법만 확인할 때 쓰는 컴파일러(Mono).
_MONO_COMPILER = "mcs"
_VERSION_PARTS = 4

_VERSION_TEMPLATE = """using System.Reflection;

[assembly: AssemblyVersion("{file_version}")]
[assembly: AssemblyFileVersion("{file_version}")]
[assembly: AssemblyInformationalVersion("{version}")]
"""


def file_version(version: str) -> str:
    """
    판 번호를 Windows의 파일 버전(숫자 네 자리)으로 바꿉니다.

    @param version: 판 번호(예: `0.1.0`, `0.2.0-rc1`)
    @returns: 파일 버전(예: `0.1.0.0`). 숫자가 아닌 꼬리는 버립니다.
    """
    numbers: list[str] = []
    for part in version.split("-", 1)[0].split("."):
        if not part.isdigit():
            break
        numbers.append(part)
    numbers = numbers[:_VERSION_PARTS]
    numbers.extend("0" for _ in range(_VERSION_PARTS - len(numbers)))
    return ".".join(numbers)


def _find_compiler(context: BuildContext) -> tuple[str, bool]:
    """
    C# 컴파일러를 찾습니다.

    @returns: (컴파일러의 위치, Mono의 컴파일러인지)
    @raises PackageBuildError: 찾지 못했을 때
    """
    if is_windows():
        windows_folder = os.environ.get(_WINDOWS_FOLDER_VARIABLE, r"C:\Windows")
        compiler = Path(windows_folder) / _FRAMEWORK_COMPILER
        if compiler.is_file():
            return str(compiler), False
        raise PackageBuildError(f"C# 컴파일러를 찾지 못했습니다: {compiler}")
    return context.require_program(_MONO_COMPILER), True


async def build_launchers(context: BuildContext) -> None:
    """
    실행 파일과 명령줄 도구를 빌드해 런타임 패키지의 루트에 둡니다.

    @param context: 빌드의 환경
    """
    source_folder = context.repo_root / _SOURCE_FOLDER
    source = source_folder / _SOURCE_NAME
    icon = source_folder / _ICON_NAME
    compiler, is_mono = _find_compiler(context)

    # 1) 판 번호를 실행 파일의 속성에 넣을 소스를 만듭니다.
    version_source = context.work_dir / _VERSION_SOURCE_NAME
    version_source.parent.mkdir(parents=True, exist_ok=True)
    version_source.write_text(
        _VERSION_TEMPLATE.format(
            file_version=file_version(context.version), version=context.version
        ),
        encoding="utf-8",
    )

    # 2) 같은 소스로 창 없는 실행 파일과 콘솔용 도구를 만듭니다.
    switch = "-" if is_mono else "/"
    common = [f"{switch}nologo", f"{switch}optimize+", f"{switch}codepage:65001"]
    if is_mono:
        common.append("-langversion:5")
    context.layout.root.mkdir(parents=True, exist_ok=True)
    targets = (
        (GUI_LAUNCHER, [f"{switch}target:winexe", f"{switch}win32icon:{icon}"]),
        (CLI_LAUNCHER, [f"{switch}target:exe", f"{switch}define:CLI", f"{switch}win32icon:{icon}"]),
    )
    for name, options in targets:
        output = context.layout.root / name
        await context.run(
            [compiler, *common, *options, f"{switch}out:{output}", str(source), str(version_source)]
        )
    context.say(f"{GUI_LAUNCHER}와 {CLI_LAUNCHER}를 빌드했습니다.")
