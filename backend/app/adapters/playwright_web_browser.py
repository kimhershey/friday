"""
@file playwright_web_browser.py
@description adapter 계층(SVC-BLT-13) — Playwright로 설치된 Chrome을 띄워 웹 페이지를 열고 읽습니다.
@module backend.app.adapters.playwright_web_browser

Playwright를 부르는 곳은 이 파일 하나입니다(규칙 7). 페이지마다 새 프로필(쿠키와 로그인 없음)로 엽니다.
Chrome의 모든 접속은 이 PC 안의 프록시(guarded_http_proxy)를 지나고, 프록시가 PC 내부 주소와 사설 대역으로
가는 접속을 끊습니다. 넘겨 보내기와 페이지 안의 요청도 같은 길을 지납니다.
"""

import asyncio
import logging
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import Browser, Page, Playwright, Request, Route, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from backend.app.adapters.guarded_http_proxy import GuardedHttpProxy
from backend.app.ports.web_browser import (
    LoadedPage,
    PageLink,
    WebBrowserError,
    WebBrowserUnavailableError,
    WebHostNotFoundError,
    WebOfflineError,
)
from shared.config.settings import BrowserSettings

logger = logging.getLogger(__name__)

MILLISECONDS = 1000
# 본문이 열린 뒤 나머지가 다 실릴 때까지 더 기다리는 시간(초). 넘어도 읽은 데까지 씁니다.
_SETTLE_SECONDS = 3.0
# 화면을 스크립트로 그리는 사이트는 load 뒤에도 본문이 비어 있습니다. 본문이 생기기를 더 기다리는 시간.
_CONTENT_SECONDS = 3.0
# 이만큼 글이 생기면 본문이 그려진 것으로 봅니다.
_CONTENT_READY = "() => !!document.body && document.body.innerText.trim().length > 200"
# 글을 읽는 데 필요 없어 받지 않는 자원.
_SKIPPED_RESOURCES = frozenset({"image", "media", "font"})
# Chrome은 이 PC로 가는 접속을 프록시 없이 바로 보냅니다. 그것까지 프록시를 지나게 하는 표시입니다.
_PROXY_EVERYTHING = "<-loopback>"

# Chrome이 알려 주는 오류 가운데 인터넷이 끊겼음을 뜻하는 것.
_OFFLINE_ERRORS = (
    "ERR_INTERNET_DISCONNECTED",
    "ERR_NETWORK_CHANGED",
    "ERR_ADDRESS_UNREACHABLE",
    "ERR_NETWORK_ACCESS_DENIED",
    "ERR_PROXY_CONNECTION_FAILED",
)
_HOST_NOT_FOUND_ERROR = "ERR_NAME_NOT_RESOLVED"

TIMED_OUT = "정해 둔 시간 안에 열리지 않았습니다."
_NOT_OPENED = "사이트가 응답하지 않거나 웹 페이지가 아닙니다."
NOT_STARTED = "Chrome을 띄우지 못했습니다."

# 페이지에서 본문과 링크를 읽는 스크립트. 링크마다 둘러싼 묶음의 글을 함께 읽어 검색 결과의 요약으로 씁니다.
_READ_PAGE = """
() => {
  const MAX_LINKS = 400;
  const MAX_CONTEXT = 600;
  const contextOf = (anchor) => {
    const own = (anchor.innerText || '').trim().length;
    let node = anchor.parentElement;
    for (let depth = 0; node && depth < 4; depth += 1) {
      const words = (node.innerText || '').trim();
      if (words.length > own + 10) {
        return words.length <= MAX_CONTEXT ? words : '';
      }
      node = node.parentElement;
    }
    return '';
  };
  const links = Array.from(document.querySelectorAll('a[href]')).slice(0, MAX_LINKS).map((anchor) => ({
    url: anchor.href,
    text: (anchor.innerText || '').trim(),
    context: contextOf(anchor),
  }));
  return { text: document.body ? document.body.innerText : '', links };
}
"""


class PlaywrightWebBrowser:
    """Playwright로 Chrome을 다루는 브라우저 어댑터. 처음 쓸 때 프록시와 Chrome을 띄웁니다."""

    def __init__(self, settings: BrowserSettings, proxy: GuardedHttpProxy) -> None:
        """
        @param settings: 브라우저의 위치와 시간 제한
        @param proxy: Chrome의 모든 접속이 지나는 프록시. 내부 주소로 가는 접속을 끊습니다.
        """
        self._settings = settings
        self._proxy = proxy
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._starting = asyncio.Lock()

    async def _ensure_browser(self) -> Browser:
        """Chrome이 떠 있지 않으면 프록시와 함께 띄웁니다."""
        async with self._starting:
            if self._browser is not None and self._browser.is_connected():
                return self._browser
            proxy_url = await self._proxy.start()
            try:
                if self._playwright is None:
                    self._playwright = await async_playwright().start()
                options = launch_options(
                    self._settings, proxy_url, headless=self._settings.headless
                )
                self._browser = await self._playwright.chromium.launch(**options)
            except PlaywrightError as error:
                logger.warning("Chrome을 띄우지 못했습니다: %s", error.message.splitlines()[0])
                raise WebBrowserUnavailableError(NOT_STARTED) from error
            return self._browser

    async def load(self, url: str) -> LoadedPage:
        """
        페이지를 열고 본문과 링크를 읽습니다.

        @param url: 열 주소
        @returns: 읽은 페이지
        """
        browser = await self._ensure_browser()
        timeout_ms = self._settings.navigation_timeout_seconds * MILLISECONDS
        context = await browser.new_context()
        # 페이지가 거쳐 간 주소를 적어 둡니다. 프록시가 끊은 접속이 어느 것인지 알아보는 데 씁니다.
        visited: list[str] = []
        try:
            await context.route("**/*", _skip_heavy_resources)
            page = await context.new_page()
            page.on("request", lambda request: note_navigation(page, request, visited))
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except PlaywrightTimeoutError as error:
                raise WebBrowserError(TIMED_OUT) from error
            except PlaywrightError as error:
                raise refusal_of(self._proxy, visited) or translate_error(error) from error
            # 프록시가 끊은 주소에서는 빈 응답을 받습니다. 읽은 것으로 치지 않습니다.
            refusal = refusal_of(self._proxy, visited)
            if refusal is not None:
                raise refusal
            await settle(page)
            return await read_loaded_page(page)
        except PlaywrightError as error:
            raise translate_error(error) from error
        finally:
            await context.close()

    async def aclose(self) -> None:
        """Chrome과 Playwright를 닫습니다. 프록시는 만든 쪽이 닫습니다."""
        async with self._starting:
            if self._browser is not None:
                await self._browser.close()
                self._browser = None
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None


async def _skip_heavy_resources(route: Route) -> None:
    """글을 읽는 데 필요 없는 그림, 영상, 글꼴은 받지 않습니다."""
    if route.request.resource_type in _SKIPPED_RESOURCES:
        await route.abort()
        return
    await route.continue_()


async def read_loaded_page(page: Page) -> LoadedPage:
    """
    열어 둔 페이지에서 제목, 본문, 링크를 읽습니다.

    @param page: 읽을 페이지(다 실린 뒤)
    @returns: 읽은 페이지
    """
    title = await page.title()
    content = await page.evaluate(_READ_PAGE)
    return LoadedPage(
        url=page.url,
        title=title,
        text=str(content.get("text") or ""),
        links=tuple(
            PageLink(
                url=str(link.get("url") or ""),
                text=str(link.get("text") or ""),
                context=str(link.get("context") or ""),
            )
            for link in content.get("links") or ()
        ),
    )


def note_navigation(page: Page, request: Request, visited: list[str]) -> None:
    """페이지 자체가 옮겨 가는 요청이면(넘겨 보내기 포함) 그 주소를 적습니다."""
    if request.is_navigation_request() and request.frame is page.main_frame:
        visited.append(request.url)


async def settle(page: Page) -> None:
    """나머지 내용이 실릴 때까지 잠깐 기다립니다. 다 실리지 않아도 읽은 데까지 씁니다."""
    try:
        await page.wait_for_load_state("load", timeout=_SETTLE_SECONDS * MILLISECONDS)
    except PlaywrightTimeoutError:
        return
    # 유튜브 검색 결과처럼 load 뒤에 스크립트가 본문을 그리는 페이지는 본문이 생길 때까지 조금 더
    # 기다립니다. 그대로 읽으면 결과가 없는 빈 페이지로 보여, 모델이 사용자에게 직접 찾으라고 답합니다.
    try:
        await page.wait_for_function(_CONTENT_READY, timeout=_CONTENT_SECONDS * MILLISECONDS)
    except PlaywrightError:
        return


def translate_error(error: PlaywrightError) -> WebBrowserError:
    """Chrome의 오류를 이 앱의 오류로 바꿉니다."""
    message = error.message
    if any(code in message for code in _OFFLINE_ERRORS):
        return WebOfflineError(_NOT_OPENED)
    if _HOST_NOT_FOUND_ERROR in message:
        return WebHostNotFoundError(_NOT_OPENED)
    logger.info("페이지를 열지 못했습니다: %s", message.splitlines()[0])
    return WebBrowserError(_NOT_OPENED)


def launch_options(settings: BrowserSettings, proxy_url: str, *, headless: bool) -> dict[str, Any]:
    """
    Chrome을 띄울 때 넘길 값을 만듭니다. 모든 접속이 프록시를 지나게 합니다.

    @param settings: 브라우저의 위치
    @param proxy_url: 프록시의 주소
    @param headless: 창을 띄우지 않을지
    @returns: Playwright의 launch에 넘길 값
    """
    options: dict[str, Any] = {
        "headless": headless,
        "proxy": {"server": proxy_url, "bypass": _PROXY_EVERYTHING},
        # Playwright는 기본으로 Chrome의 샌드박스를 끕니다(--no-sandbox). 그러면 페이지의 코드가
        # 브라우저 밖으로 나올 길이 넓어지고, 창 위에 보안 경고가 뜹니다. 웹 페이지는 믿지 않는 내용이므로
        # 샌드박스를 켭니다.
        "chromium_sandbox": True,
    }
    # 실행 파일의 위치를 주었으면 그것을, 아니면 설치된 Chrome을 이름으로 찾습니다.
    if settings.chrome_path is not None:
        options["executable_path"] = str(settings.chrome_path)
    else:
        options["channel"] = settings.chrome_channel
    return options


def refusal_of(proxy: GuardedHttpProxy, visited: list[str]) -> WebBrowserError | None:
    """
    페이지가 마지막으로 가려던 주소를 프록시가 끊었으면 그 까닭을 내줍니다.

    @param proxy: Chrome의 접속이 지나는 프록시
    @param visited: 페이지가 거쳐 간 주소
    """
    if not visited:
        return None
    host = urlsplit(visited[-1]).hostname or ""
    return proxy.failure_of(host)
