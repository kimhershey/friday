"""
@file web_service.py
@description service 계층(SVC-BLT-09) — 웹을 검색하고 페이지를 읽습니다. 주소 확인과 길이 제한을 여기서 합니다.
@module backend.app.services.web_service

검색은 검색 엔진의 결과 페이지를 브라우저로 열어 링크를 골라냅니다(유료 검색 API를 쓰지 않습니다).
브라우저를 실제로 다루는 일은 어댑터(SVC-BLT-13)가 맡습니다.
"""

from dataclasses import dataclass
from urllib.parse import quote_plus

from backend.app.ports.web_browser import (
    LoadedPage,
    WebBrowser,
    WebHostNotFoundError,
    WebOfflineError,
)
from backend.app.services.connectivity_service import ConnectivityService
from backend.app.services.web_address_guard import WebAddressGuard
from backend.app.services.web_search_results import SearchHit, extract_results
from shared.config.settings import BrowserSettings


@dataclass(frozen=True)
class PageReading:
    """
    페이지 하나를 읽은 결과.

    @param url: 마지막에 도착한 주소
    @param title: 페이지의 제목. 없으면 주소
    @param text: 본문의 글(길면 앞부분만)
    @param is_truncated: 길어서 뒤를 잘랐는지
    """

    url: str
    title: str
    text: str
    is_truncated: bool


def _tidy(text: str) -> str:
    """본문에서 빈 줄과 줄 끝의 빈칸을 걷어 냅니다."""
    lines = (line.strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


class WebService:
    """웹 검색과 페이지 읽기를 맡는 서비스."""

    def __init__(
        self,
        *,
        browser: WebBrowser,
        guard: WebAddressGuard,
        settings: BrowserSettings,
        connectivity: ConnectivityService | None = None,
    ) -> None:
        """
        @param browser: 페이지를 여는 브라우저 어댑터
        @param guard: 가도 되는 주소인지 확인하는 문지기
        @param settings: 검색 주소와 한도
        @param connectivity: 인터넷에 닿았는지를 알려 둘 서비스. 비우면 알리지 않습니다.
        """
        self._browser = browser
        self._guard = guard
        self._settings = settings
        self._connectivity = connectivity

    async def _load(self, url: str) -> LoadedPage:
        """페이지를 열고, 인터넷에 닿았는지를 알려 둡니다."""
        try:
            page = await self._browser.load(url)
        except WebOfflineError:
            self._note(is_online=False)
            raise
        self._note(is_online=True)
        return page

    def _note(self, *, is_online: bool) -> None:
        if self._connectivity is not None:
            self._connectivity.note(is_online=is_online)

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        """
        검색어로 웹을 검색합니다.

        @param query: 검색어
        @returns: 검색 결과(화면에 나온 순서, 정해 둔 수까지)
        @raises WebOfflineError: 인터넷에 닿지 못했을 때
        @raises WebBrowserError: 결과 페이지를 열지 못했을 때
        """
        engine_url = self._settings.search_url_template.replace("{query}", quote_plus(query))
        await self._guard.check(engine_url)
        try:
            page = await self._load(engine_url)
        except WebHostNotFoundError as error:
            # 검색 엔진의 이름을 찾지 못하면 주소가 틀린 것이 아니라 인터넷이 끊긴 것입니다.
            self._note(is_online=False)
            raise WebOfflineError(str(error)) from error
        return extract_results(
            page.links, engine_url=engine_url, limit=self._settings.search_result_limit
        )

    async def read(self, url: str) -> PageReading:
        """
        웹 페이지를 열어 본문을 읽습니다.

        @param url: 읽을 주소
        @returns: 읽은 본문. 길면 정해 둔 글자 수까지만 담습니다.
        @raises WebBlockedError: 막은 주소일 때
        @raises WebBrowserError: 페이지를 열지 못했을 때
        """
        await self._guard.check(url)
        page = await self._load(url)
        text = _tidy(page.text)
        limit = self._settings.page_max_characters
        is_truncated = len(text) > limit
        return PageReading(
            url=page.url,
            title=page.title.strip() or page.url,
            text=text[:limit],
            is_truncated=is_truncated,
        )
