"""
@file installed_chrome_locator.py
@description 어댑터 — 이 PC에 Chrome이 있는지 설정에 적은 위치, PATH, Windows의 기본 설치 위치에서 찾습니다.
@module backend.app.adapters.installed_chrome_locator

찾기만 하고 띄우지 않습니다. 설치의 점검(`deploy.steps.tools`)과 같은 자리를 봅니다.
"""

import asyncio
import os
import shutil
from collections.abc import Callable, Mapping

from shared.config.chrome_location import find_installed_chrome
from shared.config.settings import BrowserSettings


class InstalledChromeLocator:
    """
    설치된 Chrome을 찾는 어댑터.

    @param settings: Chrome의 설정. 위치를 적어 두었으면 그 파일만 봅니다.
    @param environment: 환경변수. 비우면 지금 프로세스의 것을 씁니다. 테스트에서 바꿉니다.
    @param find_on_path: PATH에서 프로그램을 찾는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        settings: BrowserSettings,
        *,
        environment: Mapping[str, str] | None = None,
        find_on_path: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._settings = settings
        self._environment = environment if environment is not None else os.environ
        self._find_on_path = find_on_path

    async def is_installed(self) -> bool:
        """쓸 수 있는 Chrome이 있는지 알아봅니다."""
        try:
            return await asyncio.to_thread(self._look)
        except OSError:
            return False

    def _look(self) -> bool:
        # 위치를 적어 두었으면 브라우저 어댑터도 그 파일만 씁니다.
        configured = self._settings.chrome_path
        if configured is not None:
            return configured.is_file()
        return find_installed_chrome(self._find_on_path, self._environment) is not None
