"""
@file web_operation_service.py
@description service 계층(SVC-BLT-09) — Chrome 창에서 사이트를 열고, 누르고, 입력합니다. 마지막으로 본 페이지를 기억합니다(WB-06).
@module backend.app.services.web_operation_service

도구는 요소를 번호로 가리킵니다. 번호는 마지막으로 본 페이지의 것이라, 여기서 그 페이지를 기억해 두고
등급을 정할 때와 수행할 때 같은 요소인지 확인합니다. 브라우저를 실제로 다루는 일은 어댑터(SVC-BLT-13)가 맡습니다.
"""

from collections.abc import Awaitable

from backend.app.ports.web_browser import OperatedBrowser, PageElement, PageView, WebBrowserError
from backend.app.services.web_address_guard import WebAddressGuard

_NO_ELEMENT = "그 번호의 요소가 없습니다. browser_look으로 페이지를 다시 보고 번호를 확인하세요."
_CHANGED = "본 뒤에 페이지가 그 요소를 바꿨습니다. 수행하지 않았습니다. browser_look으로 페이지를 다시 보세요."


class UnseenElementError(WebBrowserError):
    """
    마지막으로 본 페이지에 그 번호가 없거나, 본 뒤에 페이지가 그 요소를 바꿨습니다.

    Chrome에서 아무것도 하지 않은 실패입니다. 모델이 페이지를 다시 보고 고르게 둡니다.
    """


class WebOperationService:
    """Chrome 창의 조작을 맡는 서비스."""

    def __init__(self, *, browser: OperatedBrowser, guard: WebAddressGuard) -> None:
        """
        @param browser: Chrome 창을 조작하는 어댑터
        @param guard: 가도 되는 주소인지 확인하는 문지기
        """
        self._browser = browser
        self._guard = guard
        self._view: PageView | None = None

    @property
    def last_view(self) -> PageView | None:
        """마지막으로 본 페이지. 아직 연 페이지가 없으면 None"""
        return self._view

    def element(self, ref: int) -> PageElement | None:
        """
        마지막으로 본 페이지에서 그 번호의 요소를 찾습니다.

        @param ref: 요소의 번호
        @returns: 요소. 없으면 None
        """
        if self._view is None:
            return None
        return next((item for item in self._view.elements if item.ref == ref), None)

    async def open(self, url: str) -> PageView:
        """
        조작하는 창에서 주소를 엽니다.

        @param url: 열 주소
        @raises WebBlockedError: 막은 주소일 때
        @raises WebBrowserError: 열지 못했을 때
        """
        await self._guard.check(url)
        return await self._remember(self._browser.open(url))

    async def look(self) -> PageView:
        """
        지금 떠 있는 페이지를 다시 읽습니다.

        @raises WebBrowserError: 연 페이지가 없을 때
        """
        return await self._remember(self._browser.look())

    async def click(self, ref: int) -> PageView:
        """
        마지막으로 본 페이지의 요소를 누릅니다.

        @param ref: 요소의 번호
        @raises WebBrowserError: 그런 요소가 없거나, 본 뒤에 바뀌었거나, 누르지 못했을 때
        """
        await self._confirm_unchanged(ref)
        return await self._remember(self._browser.click(ref))

    async def fill(self, ref: int, text: str, *, submit: bool) -> PageView:
        """
        마지막으로 본 페이지의 입력 칸에 글을 넣습니다.

        @param ref: 입력 칸의 번호
        @param text: 넣을 글
        @param submit: 넣은 뒤 Enter를 눌러 제출할지
        @raises WebBrowserError: 그런 칸이 없거나, 본 뒤에 바뀌었거나, 넣지 못했을 때
        """
        await self._confirm_unchanged(ref)
        return await self._remember(self._browser.fill(ref, text, submit=submit))

    async def _confirm_unchanged(self, ref: int) -> None:
        """
        등급을 정할 때 본 요소와 지금의 요소가 같은지 확인합니다.

        승인을 받은 뒤에 페이지가 단추의 글이나 종류를 바꿔 다른 동작을 시키는 일을 막습니다.
        """
        seen = self.element(ref)
        if seen is None:
            raise UnseenElementError(_NO_ELEMENT)
        now = await self._browser.describe(ref)
        if now != seen:
            # 본 것과 달라진 페이지입니다. 번호를 다시 매기도록 잊습니다.
            self._view = None
            raise UnseenElementError(_CHANGED)

    async def _remember(self, loading: Awaitable[PageView]) -> PageView:
        """조작의 결과로 받은 페이지를 마지막으로 본 페이지로 적어 둡니다."""
        try:
            view = await loading
        except WebBrowserError:
            # 실패한 뒤의 페이지는 알 수 없습니다. 번호를 다시 매기도록 잊습니다.
            self._view = None
            raise
        self._view = view
        return view
