"""
@file web_service.py
@description service 계층(SVC-BLT-09) — 웹을 검색하고 페이지를 읽습니다. 주소 확인과 길이 제한을 여기서 합니다.
@module backend.app.services.web_service

검색은 검색 엔진의 결과 페이지를 브라우저로 열어 링크를 골라냅니다(유료 검색 API를 쓰지 않습니다).
브라우저를 실제로 다루는 일은 어댑터(SVC-BLT-13)가 맡습니다.

검색 결과 페이지는 사용자가 보는 Chrome 창의 검색 탭에서 엽니다(2026-12-20 사용자 결정). 창 없이 열면 검색
엔진이 사람 확인 화면을 보내는데, 보이는 창이면 사용자가 그 화면을 직접 풀 수 있습니다. 사람 확인을 코드로
넘기지는 않습니다. 창을 쓰지 못하면(창이 없거나 로그인 창이 열려 있음) 전처럼 창 없이 엽니다.
"""

import logging
from dataclasses import dataclass
from urllib.parse import quote_plus, urlsplit

from backend.app.ports.web_browser import (
    LoadedPage,
    SearchWindow,
    WebBrowser,
    WebBrowserUnavailableError,
    WebHostNotFoundError,
    WebOfflineError,
    WebSearchCheckShownError,
    WebSearchRefusedError,
)
from backend.app.services.connectivity_service import ConnectivityService
from backend.app.services.web_address_guard import WebAddressGuard
from backend.app.services.web_search_results import SearchHit, extract_results
from shared.config.settings import BrowserSettings

logger = logging.getLogger(__name__)

SEARCH_REFUSED = "검색 엔진이 자동 검색을 막고 사람인지 확인하는 화면을 보냈습니다."
SEARCH_CHECK_SHOWN = "검색 엔진이 보낸 사람 확인 화면을 프라이데이의 Chrome 창에 띄워 두었습니다."

# 검색 엔진이 결과 대신 보내는 사람 확인 화면에 나오는 말(소문자). 엔진마다 다르므로 흔한 것을 모읍니다.
_CHALLENGE_MARKERS = (
    "bots use duckduckgo too",
    "confirm this search was made by a human",
    "unusual traffic from your computer",
    "verify you are human",
    "are you a robot",
    "i'm not a robot",
    "captcha",
)


def is_search_challenge(text: str) -> bool:
    """
    검색 결과 페이지의 본문이 사람 확인 화면인지 봅니다.

    @param text: 결과 페이지의 본문
    @returns 사람 확인 화면의 말이 있으면 True
    """
    lowered = text.lower()
    return any(marker in lowered for marker in _CHALLENGE_MARKERS)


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
        search_window: SearchWindow | None = None,
    ) -> None:
        """
        @param browser: 페이지를 여는 브라우저 어댑터
        @param guard: 가도 되는 주소인지 확인하는 문지기
        @param settings: 검색 주소와 한도
        @param connectivity: 인터넷에 닿았는지를 알려 둘 서비스. 비우면 알리지 않습니다.
        @param search_window: 검색 결과 페이지를 여는, 사용자가 보는 Chrome 창. 비우면 창 없이 엽니다.
        """
        self._search_window = search_window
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

    async def _load_results(self, engine_url: str) -> tuple[LoadedPage, bool]:
        """
        검색 결과 페이지를 엽니다. 보이는 창을 쓸 수 있으면 그 창의 검색 탭에서, 아니면 창 없이 엽니다.

        @param engine_url: 검색어를 넣은 결과 페이지의 주소
        @returns: (읽은 페이지, 사용자가 보는 창에서 열었는지)
        """
        window = self._search_window
        if window is None or not self._settings.search_in_window:
            return await self._load(engine_url), False
        try:
            page = await window.load_aside(engine_url)
        except WebBrowserUnavailableError:
            # 창을 띄우지 못했거나 로그인 창이 열려 있습니다. 전처럼 창 없이 엽니다.
            logger.info("보이는 Chrome 창을 쓰지 못해 창 없이 검색합니다.")
            return await self._load(engine_url), False
        except WebOfflineError:
            self._note(is_online=False)
            raise
        self._note(is_online=True)
        return page, True

    def _note(self, *, is_online: bool) -> None:
        if self._connectivity is not None:
            self._connectivity.note(is_online=is_online)

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        """
        검색어로 웹을 검색합니다.

        @param query: 검색어
        @returns: 검색 결과(화면에 나온 순서, 정해 둔 수까지)
        @raises WebOfflineError: 인터넷에 닿지 못했을 때
        @raises WebSearchCheckShownError: 사람 확인 화면이 사용자가 보는 창에 떴을 때
        @raises WebSearchRefusedError: 창 없이 열었는데 사람 확인 화면을 받았을 때
        @raises WebBrowserError: 결과 페이지를 열지 못했을 때
        """
        engine_url = self._settings.search_url_template.replace("{query}", quote_plus(query))
        await self._guard.check(engine_url)
        try:
            page, is_in_window = await self._load_results(engine_url)
        except WebHostNotFoundError as error:
            # 검색 엔진의 이름을 찾지 못하면 주소가 틀린 것이 아니라 인터넷이 끊긴 것입니다.
            self._note(is_online=False)
            raise WebOfflineError(str(error)) from error
        hits = extract_results(
            page.links, engine_url=engine_url, limit=self._settings.search_result_limit
        )
        # 결과가 없을 때, 검색 엔진이 결과 대신 사람 확인 화면을 보냈는지 가립니다. 그 화면을 "결과 없음"으로
        # 넘기면 모델이 검색어가 틀린 줄 알고 그만두거나 "찾을 수 없다"고 답합니다.
        if not hits and is_search_challenge(page.text):
            # 주소에는 사용자의 검색어가 들어 있어 남기지 않고, 어느 검색 엔진인지만 남깁니다(규칙 8).
            logger.warning(
                "검색 엔진이 자동 검색을 막아 사람 확인 화면을 보냈습니다: %s",
                urlsplit(page.url).hostname or "",
            )
            # 보이는 창에서 열었으면 확인 화면이 그 창에 떠 있습니다. 창을 펴서 보이고, 사용자가 직접 풀도록 알립니다.
            if is_in_window and self._search_window is not None:
                await self._search_window.show_check()
                raise WebSearchCheckShownError(SEARCH_CHECK_SHOWN)
            raise WebSearchRefusedError(SEARCH_REFUSED)
        # 결과를 읽었으면 창을 비켜 둡니다: 조작하던 탭이 있으면 그 탭을 앞에, 없으면 창을 내려 둡니다.
        if is_in_window and self._search_window is not None:
            await self._search_window.put_aside()
        return hits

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
