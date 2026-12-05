"""
@file chrome_location.py
@description 설치된 Chrome을 찾는 방법 — 설치의 점검과 첫 설정의 점검이 같은 자리를 봅니다.
@module shared.config.chrome_location

찾기만 합니다. Chrome을 띄우는 일은 백엔드의 브라우저 어댑터가 맡습니다.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

# Chrome을 찾아볼 이름과 자리. 자리는 Windows의 기본 설치 위치입니다.
CHROME_NAMES = ("chrome", "google-chrome", "google-chrome-stable")
CHROME_WINDOWS_PARTS = ("Google", "Chrome", "Application", "chrome.exe")
CHROME_ROOT_VARIABLES = ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")


def find_installed_chrome(
    find_on_path: Callable[[str], str | None], environment: Mapping[str, str]
) -> str | None:
    """
    PATH와 Windows의 기본 설치 위치에서 Chrome을 찾습니다.

    @param find_on_path: PATH에서 프로그램을 찾는 함수. 없으면 None을 돌려줍니다.
    @param environment: 환경변수. Windows의 기본 설치 위치를 찾을 때 씁니다.
    @returns: 찾은 위치. 없으면 None
    """
    # 1) PATH
    for name in CHROME_NAMES:
        path = find_on_path(name)
        if path is not None:
            return path

    # 2) Windows의 기본 설치 위치
    for variable in CHROME_ROOT_VARIABLES:
        root = environment.get(variable)
        if not root:
            continue
        candidate = Path(root).joinpath(*CHROME_WINDOWS_PARTS)
        if candidate.is_file():
            return str(candidate)
    return None
