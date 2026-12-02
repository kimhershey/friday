"""
@file windows_powershell.py
@description PC 제어와 조회(HST-CTL) — 호스트 에이전트가 정해 둔 PowerShell 구문을 돌리는 한 곳입니다.
@module agent.control.windows_powershell

사용자가 시킨 셸 명령은 여기가 아니라 `subprocess_shell_runner`가 돌립니다. 여기서는 코드에 적어 둔
고정된 구문(설치 목록, 무선 장치, 밝기)만 돌립니다. Windows에서만 씁니다.
"""

import sys

# 출력을 UTF-8로 맞추는 준비 구문. 한글 이름이 깨지지 않게 합니다.
_UTF8_PREAMBLE = "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
_NOT_WINDOWS = "PowerShell 구문은 Windows에서만 돌립니다."

# 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
if sys.platform == "win32":
    import shutil
    import subprocess

    _WINDOWS_POWERSHELL = "powershell.exe"
    _POWERSHELL_CORE = "pwsh.exe"

    def run_powershell(script: str, *, seconds: float, needs_windows_runtime: bool = False) -> str:
        """
        고정된 PowerShell 구문을 창 없이 돌리고 출력을 글로 돌려줍니다.

        @param script: 돌릴 구문. 코드에 적어 둔 것만 넘깁니다(사용자나 모델의 글을 넣지 않음).
        @param seconds: 기다리는 시간(초)
        @param needs_windows_runtime: Windows 런타임 API를 쓰는 구문인지. 그러면 Windows에 딸린
            PowerShell로만 돌립니다(새 PowerShell은 그 API를 바로 부르지 못함).
        @returns: 표준 출력(UTF-8)
        @raises OSError: PowerShell이 없거나, 시간 안에 끝나지 않았거나, 실패로 끝났을 때
        """
        executable = shutil.which(_WINDOWS_POWERSHELL)
        if executable is None and not needs_windows_runtime:
            executable = shutil.which(_POWERSHELL_CORE)
        if executable is None:
            raise OSError("PowerShell을 찾지 못했습니다.")
        try:
            completed = subprocess.run(  # noqa: S603 - 실행 파일과 구문이 모두 고정입니다.
                [
                    executable,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    _UTF8_PREAMBLE + script,
                ],
                capture_output=True,
                timeout=seconds,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired as error:
            raise OSError("PowerShell 구문이 시간 안에 끝나지 않았습니다.") from error
        if completed.returncode != 0:
            raise OSError(f"PowerShell 구문이 실패했습니다(종료 코드 {completed.returncode}).")
        return completed.stdout.decode("utf-8", errors="replace")

else:

    def run_powershell(script: str, *, seconds: float, needs_windows_runtime: bool = False) -> str:
        """Windows가 아니면 돌리지 않습니다."""
        raise OSError(_NOT_WINDOWS)
