"""
@file sign_in_chrome.py
@description adapter 계층(SVC-BLT-13) — 사용자가 사이트에 직접 로그인하도록 프라이데이의 프로필로 평범한 Chrome을 띄웁니다(WB-06).
@module backend.app.adapters.sign_in_chrome

프라이데이가 조작하는 Chrome은 Playwright가 원격 조작으로 띄운 창이라, 구글처럼 그런 브라우저의 로그인을
받지 않는 사이트가 있습니다. 로그인할 때만 원격 조작 없이 같은 프로필로 Chrome을 띄워 사용자가 직접
로그인하게 하고, 그 창을 닫으면 프라이데이가 같은 프로필을 다시 조작합니다. 로그인 상태는 프로필에 남습니다.
조작 흔적을 숨기는 식으로 사이트의 검사를 속이지는 않습니다.
"""

import os
from collections.abc import Mapping
from pathlib import Path

from shared.config.settings import BrowserSettings

# Playwright의 channel 이름마다 Windows에 설치되는 위치(설치 폴더 아래).
_CHANNEL_PATHS: Mapping[str, tuple[str, ...]] = {
    "chrome": ("Google", "Chrome", "Application", "chrome.exe"),
    "chrome-beta": ("Google", "Chrome Beta", "Application", "chrome.exe"),
    "chrome-dev": ("Google", "Chrome Dev", "Application", "chrome.exe"),
    "chrome-canary": ("Google", "Chrome SxS", "Application", "chrome.exe"),
    "msedge": ("Microsoft", "Edge", "Application", "msedge.exe"),
    "msedge-beta": ("Microsoft", "Edge Beta", "Application", "msedge.exe"),
    "msedge-dev": ("Microsoft", "Edge Dev", "Application", "msedge.exe"),
}
_INSTALL_ROOTS = ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")


def installed_chrome(
    settings: BrowserSettings, environ: Mapping[str, str] = os.environ
) -> Path | None:
    """
    프라이데이가 쓰는 Chrome의 실행 파일을 찾습니다.

    @param settings: 브라우저 설정. 실행 파일의 위치를 주었으면 그것을 씁니다.
    @param environ: 설치 폴더를 알려 주는 환경변수
    @returns: 실행 파일의 위치. 찾지 못하면 None
    """
    if settings.chrome_path is not None:
        return settings.chrome_path if settings.chrome_path.is_file() else None
    parts = _CHANNEL_PATHS.get(settings.chrome_channel)
    if parts is None:
        return None
    for root in _INSTALL_ROOTS:
        base = environ.get(root)
        if not base:
            continue
        candidate = Path(base).joinpath(*parts)
        if candidate.is_file():
            return candidate
    return None


def sign_in_command(executable: Path, profile_dir: Path) -> tuple[str, ...]:
    """
    로그인할 Chrome을 띄우는 명령. 원격 조작 통로와 자동화 표시 없이, 프라이데이의 프로필만 줍니다.

    @param executable: Chrome 실행 파일
    @param profile_dir: 프라이데이 Chrome의 프로필 폴더
    """
    return (
        str(executable),
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
    )
