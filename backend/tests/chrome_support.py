"""
@file chrome_support.py
@description 실제 브라우저를 쓰는 통합 테스트가 함께 쓰는 도우미입니다. 시험에 쓸 Chrome의 실행 파일을 찾습니다.
@module backend.tests.chrome_support

실행 파일은 환경변수 FRIDAY_TEST_CHROME_PATH로 줄 수 있습니다. 없으면 PATH에서 이름으로 찾습니다.
"""

import os
import shutil
from pathlib import Path

_CHROME_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
_PRELOADED_CHROMIUM = Path("/opt/pw-browsers/chromium")


def find_chrome() -> Path | None:
    """
    시험에 쓸 Chrome이나 Chromium의 실행 파일을 찾습니다.

    @returns: 실행 파일의 위치. 찾지 못하면 None
    """
    configured = os.environ.get("FRIDAY_TEST_CHROME_PATH")
    if configured:
        return Path(configured)
    for name in _CHROME_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    if _PRELOADED_CHROMIUM.exists():
        return _PRELOADED_CHROMIUM
    return None
