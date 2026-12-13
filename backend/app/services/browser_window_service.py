"""
@file browser_window_service.py
@description service 계층(SVC-BLT-13) — 사용자가 사이트에 직접 로그인하도록 프라이데이의 Chrome 프로필로 로그인 창을 띄웁니다(WB-06).
@module backend.app.services.browser_window_service

프라이데이의 Chrome은 사용자의 Chrome과 다른 전용 프로필을 씁니다. 사용자의 로그인을 옮겨 오지 않으므로
(옮기면 프라이데이가 사용자의 모든 계정으로 움직일 수 있게 됩니다), 필요한 사이트에만 사용자가 직접
로그인해 둡니다. 구글처럼 원격 조작하는 브라우저의 로그인을 받지 않는 사이트가 있어, 로그인 창은 원격 조작
없이 같은 프로필로 띄웁니다. 전용 프로필이라 로그인 상태가 남습니다.
"""

import logging

from backend.app.core.errors import ApiError
from backend.app.ports.web_browser import OperatedBrowser, WebBrowserError

logger = logging.getLogger(__name__)

# 웹이 문구를 고를 때 쓰는 오류 코드.
CODE_UNAVAILABLE = "browser_unavailable"


class BrowserWindowService:
    """
    프라이데이 Chrome 프로필의 로그인 창을 띄우는 서비스.

    @param operator: 프라이데이가 조작하는 Chrome 창
    """

    def __init__(self, *, operator: OperatedBrowser) -> None:
        self._operator = operator

    async def open_sign_in(self) -> None:
        """
        로그인 창을 띄웁니다. 프라이데이가 조작하던 창은 닫힙니다.

        @raises ApiError: Chrome을 찾지 못했거나 띄우지 못했을 때(503)
        """
        try:
            await self._operator.open_sign_in()
        except WebBrowserError as error:
            logger.warning("로그인 창을 띄우지 못했습니다: %s", error)
            raise ApiError(503, CODE_UNAVAILABLE, "Chrome 창을 띄우지 못했습니다.") from error
