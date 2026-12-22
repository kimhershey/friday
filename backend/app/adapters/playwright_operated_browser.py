"""
@file playwright_operated_browser.py
@description adapter 계층(SVC-BLT-13) — Playwright로 Chrome 창 하나를 띄워 사이트를 열고, 누르고, 입력합니다(WB-06).
@module backend.app.adapters.playwright_operated_browser

읽기만 하는 어댑터와 달리 프라이데이 전용 프로필을 쓰는 창 하나가 이어집니다(로그인 상태가 남습니다).
사용자가 쓰는 Chrome의 프로필은 건드리지 않습니다. 모든 접속은 읽기와 같은 프록시를 지납니다.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from backend.app.adapters.guarded_http_proxy import GuardedHttpProxy
from backend.app.adapters.playwright_web_browser import (
    MILLISECONDS,
    NOT_STARTED,
    TIMED_OUT,
    launch_options,
    note_navigation,
    read_loaded_page,
    refusal_of,
    settle,
    translate_error,
)
from backend.app.adapters.sign_in_chrome import installed_chrome, sign_in_command
from backend.app.ports.web_browser import (
    LoadedPage,
    PageElement,
    PageView,
    WebBrowserError,
    WebBrowserUnavailableError,
)
from shared.config.settings import BrowserSettings

logger = logging.getLogger(__name__)

# Chrome 창의 상태(개발자 도구 프로토콜의 Browser.setWindowBounds가 받는 값).
_WINDOW_MINIMIZED = "minimized"
_WINDOW_NORMAL = "normal"


async def _set_window_state(page: Page, state: str) -> None:
    """
    페이지가 든 Chrome 창을 내리거나 폅니다. 하지 못해도 검색은 이미 끝났으므로 넘어갑니다.

    @param page: 창을 가리키는 데 쓸 페이지
    @param state: 창의 상태(`_WINDOW_MINIMIZED`, `_WINDOW_NORMAL`)
    """
    try:
        session = await page.context.new_cdp_session(page)
        try:
            window = await session.send("Browser.getWindowForTarget")
            bounds = {"windowState": state}
            await session.send(
                "Browser.setWindowBounds", {"windowId": window["windowId"], "bounds": bounds}
            )
        finally:
            await session.detach()
    except PlaywrightError as error:
        # 창 없이 도는 시험용 브라우저는 창의 상태를 바꾸지 못합니다.
        logger.info("Chrome 창의 상태를 %s(으)로 바꾸지 못했습니다: %s", state, error)


SIGN_IN_OPEN = (
    "로그인 창이 열려 있어 프라이데이가 브라우저를 조작하지 못합니다. "
    "로그인을 마치고 그 Chrome 창을 닫으면 다시 조작할 수 있습니다."
)
_CHROME_NOT_FOUND = "로그인할 Chrome을 찾지 못했습니다."


class _SignInProcess(Protocol):
    """로그인할 Chrome 프로세스. 끝났는지만 봅니다."""

    @property
    def returncode(self) -> int | None: ...


Spawn = Callable[[Sequence[str]], Awaitable[_SignInProcess]]


async def _spawn_detached(command: Sequence[str]) -> _SignInProcess:
    """셸을 거치지 않고 띄웁니다. 입출력은 잇지 않습니다."""
    return await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )


# 요소 하나를 누르거나 채우는 시간 제한(초).
_ACTION_SECONDS = 8.0
_REF_ATTRIBUTE = "data-friday-ref"
# 누른 뒤 새 탭이 열리는지 기다려 보는 시간(초). 새 탭은 누른 직후가 아니라 조금 뒤에 생깁니다.
_NEW_TAB_SECONDS = 0.4
# 탭이 거쳐 간 주소 가운데 남겨 두는 수. 마지막 것만 봅니다.
_KEPT_VISITS = 20

_NO_PAGE = "아직 연 페이지가 없습니다. browser_open으로 사이트를 먼저 여세요."
_NO_ELEMENT = "그 번호의 요소가 지금 페이지에 없습니다. browser_look으로 페이지를 다시 보세요."
_NOT_DONE = "요소를 누르거나 채우지 못했습니다. 가려져 있거나 쓸 수 없는 상태입니다."
# 요소가 http나 https 주소로 옮겨 가는 링크인지 봅니다.
_IS_NAVIGATING_LINK = (
    "element => element instanceof HTMLAnchorElement && /^https?:/i.test(element.href)"
)

# 페이지에서 본문과 조작할 수 있는 요소를 읽는 스크립트.
# only가 없으면 요소에 번호를 새로 매겨 모두 돌려주고, 있으면 그 번호의 요소 하나만 지금 모습으로 돌려줍니다.
_SNAPSHOT = """
(only) => {
  const MAX_ELEMENTS = 60;
  const MAX_LABEL = 80;
  const REF = 'data-friday-ref';
  const SELECTOR = 'a[href], button, input:not([type="hidden"]), textarea, select, '
    + '[role="button"], [role="link"], [role="searchbox"]';
  const SEARCH_NAME = /(^|[^a-z])(q|query|search|keyword|kw)([^a-z]|$)/;
  const PAYMENT_NAME = /card.?(number|num|no)|ccnum|cvc|cvv|card.?expir/;
  const isPaymentField = (el) => {
    const auto = (el.getAttribute('autocomplete') || '').toLowerCase();
    const name = ((el.getAttribute('name') || '') + ' ' + (el.id || '')).toLowerCase();
    return auto.startsWith('cc-') || PAYMENT_NAME.test(name);
  };
  const isVisible = (el) => {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const describe = (el) => {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const role = (el.getAttribute('role') || '').toLowerCase();
    let kind = 'button';
    if (tag === 'a' || role === 'link') kind = 'link';
    else if (tag === 'select') kind = 'select';
    else if (tag === 'textarea' || role === 'searchbox') kind = 'field';
    else if (tag === 'input') {
      if (type === 'checkbox' || type === 'radio') kind = 'checkbox';
      else if (['submit', 'button', 'image', 'reset'].includes(type)) kind = 'button';
      else kind = 'field';
    }
    const form = el.form || el.closest('form');
    const fromLabel = el.labels && el.labels.length ? el.labels[0].innerText : '';
    const shown = tag === 'input' ? (kind === 'button' ? el.value : '') : (el.innerText || '');
    const label = (shown || fromLabel || el.getAttribute('aria-label') || el.getAttribute('placeholder')
      || el.getAttribute('title') || el.getAttribute('name') || '').replace(/\\s+/g, ' ').trim().slice(0, MAX_LABEL);
    const hasPassword = !!(form && form.querySelector('input[type="password"]'));
    const fieldNames = form ? Array.from(form.querySelectorAll('input, textarea'))
      .map((field) => ((field.getAttribute('name') || '') + ' ' + (field.id || '')).toLowerCase()) : [];
    const method = form ? (form.getAttribute('method') || 'get').toLowerCase() : '';
    // 검색 양식: 주소로 보내는(GET) 양식이고 비밀번호 칸이 없으며 검색어 칸이 있는 것만 봅니다.
    const isSearchForm = !!form && method === 'get' && !hasPassword && (
      (form.getAttribute('role') || '').toLowerCase() === 'search'
      || !!form.querySelector('input[type="search"], [role="searchbox"]')
      || fieldNames.some((name) => SEARCH_NAME.test(name)));
    const submits = kind === 'button' && !!form && (tag === 'button'
      ? (type === '' || type === 'submit') : (type === 'submit' || type === 'image'));
    // 다른 주소로 옮겨 가기만 하는 링크: http(s) 주소가 있고, 받기(download)나 스크립트 동작이 붙지 않은 것.
    const rawHref = tag === 'a' ? (el.getAttribute('href') || '') : '';
    const navigates = tag === 'a' && /^https?:/.test(el.href || '') && !rawHref.startsWith('#')
      && !el.hasAttribute('download') && !el.hasAttribute('onclick');
    return {
      kind,
      label,
      navigates,
      is_password: type === 'password',
      is_search: isSearchForm,
      is_payment: kind === 'field' && isPaymentField(el),
      submits,
      in_login_form: hasPassword,
    };
  };

  if (only !== null) {
    const el = document.querySelector(`[${REF}="${only}"]`);
    return el ? describe(el) : null;
  }
  document.querySelectorAll(`[${REF}]`).forEach((el) => el.removeAttribute(REF));
  const elements = [];
  for (const el of document.querySelectorAll(SELECTOR)) {
    if (elements.length >= MAX_ELEMENTS) break;
    if (!isVisible(el) || el.disabled) continue;
    const ref = elements.length + 1;
    el.setAttribute(REF, String(ref));
    elements.push({ ref, ...describe(el) });
  }
  const hasPaymentForm = Array.from(document.querySelectorAll('input')).some(isPaymentField);
  // 보이는 영상이나 소리. 없으면 null, 하나라도 재생 중이면 true.
  const media = Array.from(document.querySelectorAll('video, audio'))
    .filter((m) => m.tagName.toLowerCase() === 'audio' || isVisible(m));
  // 소리를 끈 채 도는 미리보기(검색 결과의 영상 미리보기)는 재생으로 치지 않습니다.
  const playingMedia = media.length === 0 ? null
    : media.some((m) => !m.paused && !m.ended && !m.muted && m.volume > 0);
  return {
    text: document.body ? document.body.innerText : '',
    elements,
    has_payment_form: hasPaymentForm,
    playing_media: playingMedia,
  };
}
"""

# 보이는 영상이 없거나, 있으면 하나라도 소리를 내며 재생을 시작했는지(그때까지 기다림).
_MEDIA_STARTED = """() => {
  const media = Array.from(document.querySelectorAll('video')).filter((m) => {
    const box = m.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  });
  return media.length === 0 || media.some((m) => !m.paused && !m.ended && !m.muted);
}"""
_MEDIA_WAIT_MS = 3000

# 사람이 누르지 않아도 영상이 소리와 함께 재생되게 하는 Chrome 설정.
_AUTOPLAY_WITH_SOUND = "--autoplay-policy=no-user-gesture-required"


def _element(ref: int, data: dict[str, Any]) -> PageElement:
    """스크립트가 돌려준 요소 하나를 읽습니다."""
    return PageElement(
        ref=ref,
        kind=str(data.get("kind") or "button"),
        label=str(data.get("label") or ""),
        is_password=bool(data.get("is_password")),
        is_search=bool(data.get("is_search")),
        is_payment=bool(data.get("is_payment")),
        submits=bool(data.get("submits")),
        in_login_form=bool(data.get("in_login_form")),
        navigates=bool(data.get("navigates")),
    )


class PlaywrightOperatedBrowser:
    """Playwright로 Chrome 창 하나를 조작하는 어댑터. 처음 쓸 때 창을 띄웁니다."""

    def __init__(
        self,
        settings: BrowserSettings,
        proxy: GuardedHttpProxy,
        profile_dir: Path,
        *,
        spawn: Spawn = _spawn_detached,
        find_chrome: Callable[[BrowserSettings], Path | None] = installed_chrome,
    ) -> None:
        """
        @param settings: 브라우저의 위치와 시간 제한
        @param proxy: Chrome의 모든 접속이 지나는 프록시
        @param profile_dir: 프라이데이 전용 Chrome 프로필을 둘 곳
        @param spawn: 로그인할 Chrome을 띄우는 구현. 테스트에서 바꿔 끼웁니다.
        @param find_chrome: Chrome 실행 파일을 찾는 구현. 테스트에서 바꿔 끼웁니다.
        """
        self._spawn = spawn
        self._find_chrome = find_chrome
        self._sign_in: _SignInProcess | None = None
        self._settings = settings
        self._proxy = proxy
        self._profile_dir = profile_dir
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._visited: list[str] = []
        # 검색 결과를 읽는 탭. 조작하는 탭과 따로 둡니다.
        self._search_page: Page | None = None
        self._search_visited: list[str] = []
        self._opening_search_page = False
        self._tab_opened = asyncio.Event()
        # 창 하나를 차례로 쓰도록, 조작은 한 번에 하나만 합니다.
        self._busy = asyncio.Lock()

    async def _ensure_context(self) -> BrowserContext:
        """조작하는 창이 없으면(사용자가 닫은 경우 포함) 띄웁니다."""
        if self._context is not None:
            return self._context
        # 로그인 창이 같은 프로필을 쓰는 동안에는 띄울 수 없습니다.
        if self._sign_in_is_open():
            raise WebBrowserUnavailableError(SIGN_IN_OPEN)
        proxy_url = await self._proxy.start()
        try:
            if self._playwright is None:
                self._playwright = await async_playwright().start()
            self._profile_dir.mkdir(parents=True, exist_ok=True)
            options = launch_options(
                self._settings, proxy_url, headless=self._settings.operate_headless
            )
            # 파일 받기는 PC에 파일을 만드는 일이라 여기서는 하지 않습니다.
            options["accept_downloads"] = False
            # 틀어 달라고 한 영상이 소리와 함께 재생되게 합니다. 영상 링크가 미리보기에 가려져 누르기를
            # 링크에 바로 보내면 Chrome이 사람이 누른 것으로 보지 않아, 영상이 소리 없이 재생됩니다.
            options["args"] = [*options.get("args", ()), _AUTOPLAY_WITH_SOUND]
            context = await self._playwright.chromium.launch_persistent_context(
                str(self._profile_dir), **options
            )
        except PlaywrightError as error:
            logger.warning(
                "조작할 Chrome 창을 띄우지 못했습니다: %s", error.message.splitlines()[0]
            )
            raise WebBrowserUnavailableError(NOT_STARTED) from error
        context.on("close", lambda _context: self._forget())
        # 새 탭이 열리면 그 탭을 이어서 조작합니다.
        context.on("page", self._adopt)
        self._context = context
        return context

    def _forget(self) -> None:
        """창이 닫혔음을 적어 둡니다. 다음에 쓸 때 다시 띄웁니다."""
        self._context = None
        self._page = None
        self._search_page = None

    def _adopt(self, page: Page) -> None:
        """이 탭을 조작하는 탭으로 삼고, 탭이 옮겨 가는 주소를 적기 시작합니다."""
        # 검색 결과를 읽으려고 연 탭은 조작하는 탭이 아닙니다.
        if self._opening_search_page or page is self._search_page:
            return
        self._page = page
        self._tab_opened.set()
        page.on("request", lambda request: note_navigation(page, request, self._visited))

    async def _current_page(self, *, create: bool) -> Page:
        """조작하는 탭을 내줍니다. 없으면 만들거나(create) 없다고 알립니다."""
        if self._page is not None and not self._page.is_closed():
            return self._page
        if not create:
            raise WebBrowserError(_NO_PAGE)
        context = await self._ensure_context()
        open_pages = [
            page for page in context.pages if not page.is_closed() and page is not self._search_page
        ]
        page = open_pages[-1] if open_pages else await context.new_page()
        if self._page is not page:
            self._adopt(page)
        return page

    async def _view(self, page: Page) -> PageView:
        """페이지의 본문과 요소를 읽고, 요소에 번호를 새로 매깁니다."""
        # 접속이 프록시에서 끊긴 주소에서는 빈 응답을 받습니다. 읽은 것으로 치지 않습니다.
        del self._visited[:-_KEPT_VISITS]
        refusal = refusal_of(self._proxy, self._visited)
        if refusal is not None:
            raise refusal
        await settle(page)
        # 영상 페이지는 열리고 조금 뒤에 저절로 재생됩니다. 재생 중인지 알리기 전에 잠깐 기다립니다.
        with contextlib.suppress(PlaywrightError):
            await page.wait_for_function(_MEDIA_STARTED, timeout=_MEDIA_WAIT_MS)
        title = await page.title()
        content = await page.evaluate(_SNAPSHOT, None)
        elements = tuple(_element(int(item["ref"]), item) for item in content.get("elements") or ())
        playing = content.get("playing_media")
        return PageView(
            url=page.url,
            title=title,
            text=str(content.get("text") or ""),
            elements=elements,
            has_payment_form=bool(content.get("has_payment_form")),
            playing_media=playing if isinstance(playing, bool) else None,
        )

    async def open(self, url: str) -> PageView:
        """조작하는 창에서 주소를 엽니다."""
        async with self._busy:
            page = await self._current_page(create=True)
            timeout_ms = self._settings.navigation_timeout_seconds * MILLISECONDS
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except PlaywrightTimeoutError as error:
                raise WebBrowserError(TIMED_OUT) from error
            except PlaywrightError as error:
                raise refusal_of(self._proxy, self._visited) or translate_error(error) from error
            # 검색 탭이 앞에 남아 있으면 연 페이지가 뒤쪽 탭에 가려집니다. 연 탭을 앞에 둡니다.
            with contextlib.suppress(PlaywrightError):
                await page.bring_to_front()
            return await self._view(page)

    async def _search_tab(self) -> Page:
        """검색 결과를 읽는 탭을 내줍니다. 없거나 사용자가 닫았으면 새로 엽니다."""
        if self._search_page is not None and not self._search_page.is_closed():
            return self._search_page
        context = await self._ensure_context()
        # 새 탭이 열렸다는 알림(_adopt)이 이 탭을 조작하는 탭으로 삼지 않게 표시해 둡니다.
        self._opening_search_page = True
        try:
            page = await context.new_page()
        finally:
            self._opening_search_page = False
        visited = self._search_visited
        page.on("request", lambda request: note_navigation(page, request, visited))
        self._search_page = page
        return page

    async def load_aside(self, url: str) -> LoadedPage:
        """
        창의 검색 탭에서 주소를 열고 본문과 링크를 읽습니다. 창을 앞으로 가져오지는 않습니다.

        @param url: 열 주소
        @returns: 읽은 페이지
        """
        async with self._busy:
            timeout_ms = self._settings.navigation_timeout_seconds * MILLISECONDS
            try:
                page = await self._search_tab()
                self._search_visited.clear()
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                except PlaywrightTimeoutError as error:
                    raise WebBrowserError(TIMED_OUT) from error
                except PlaywrightError as error:
                    refusal = refusal_of(self._proxy, self._search_visited)
                    raise refusal or translate_error(error) from error
                # 프록시가 끊은 주소에서는 빈 응답을 받습니다. 읽은 것으로 치지 않습니다.
                refusal = refusal_of(self._proxy, self._search_visited)
                if refusal is not None:
                    raise refusal
                await settle(page)
                return await read_loaded_page(page)
            except PlaywrightError as error:
                raise translate_error(error) from error

    async def put_aside(self) -> None:
        """
        검색을 마친 창을 비켜 둡니다(2026-12-22 사용자 결정: 검색이 끝나면 내려 둠).

        조작하던 탭이 있으면 사용자가 보던 것이므로 그 탭을 다시 앞에 보이고 창은 그대로 둡니다.
        검색 탭뿐이면 창을 작업 표시줄로 내려, 하던 일을 가리지 않게 합니다.
        """
        async with self._busy:
            page = self._page
            if page is not None and not page.is_closed():
                with contextlib.suppress(PlaywrightError):
                    await page.bring_to_front()
                return
            search = self._search_page
            if search is None or search.is_closed():
                return
            await _set_window_state(search, _WINDOW_MINIMIZED)

    async def show_check(self) -> None:
        """사람 확인 화면이 뜬 검색 탭을 사용자가 바로 볼 수 있게, 내려 둔 창을 펴고 그 탭을 앞에 둡니다."""
        async with self._busy:
            search = self._search_page
            if search is None or search.is_closed():
                return
            await _set_window_state(search, _WINDOW_NORMAL)
            with contextlib.suppress(PlaywrightError):
                await search.bring_to_front()

    def _sign_in_is_open(self) -> bool:
        return self._sign_in is not None and self._sign_in.returncode is None

    async def open_sign_in(self) -> None:
        """
        사용자가 직접 로그인하도록 같은 프로필로 평범한 Chrome 창을 띄웁니다. 조작하던 창은 닫습니다.

        이미 열려 있으면 같은 Chrome에 새 창을 하나 더 엽니다(Chrome이 넘겨받고 곧 끝납니다).
        """
        async with self._busy:
            executable = self._find_chrome(self._settings)
            if executable is None:
                raise WebBrowserUnavailableError(_CHROME_NOT_FOUND)
            # 두 Chrome이 한 프로필을 함께 쓸 수 없으므로 조작하던 창을 먼저 닫습니다.
            if self._context is not None:
                context = self._context
                self._forget()
                with contextlib.suppress(PlaywrightError):
                    await context.close()
            self._profile_dir.mkdir(parents=True, exist_ok=True)
            try:
                process = await self._spawn(sign_in_command(executable, self._profile_dir))
            except OSError as error:
                logger.warning("로그인할 Chrome을 띄우지 못했습니다: %s", error)
                raise WebBrowserUnavailableError(NOT_STARTED) from error
            if not self._sign_in_is_open():
                self._sign_in = process

    async def look(self) -> PageView:
        """지금 떠 있는 페이지를 다시 읽습니다."""
        async with self._busy:
            page = await self._current_page(create=False)
            try:
                return await self._view(page)
            except PlaywrightError as error:
                raise translate_error(error) from error

    async def describe(self, ref: int) -> PageElement | None:
        """
        번호를 매겨 둔 요소의 지금 모습을 읽습니다. 본 뒤에 페이지가 요소를 바꿨는지 확인하는 데 씁니다.

        @param ref: 요소의 번호
        @returns: 요소의 지금 모습. 페이지에 없으면 None
        """
        async with self._busy:
            page = await self._current_page(create=False)
            try:
                data = await page.evaluate(_SNAPSHOT, ref)
            except PlaywrightError:
                return None
            return _element(ref, data) if data else None

    async def click(self, ref: int) -> PageView:
        """마지막으로 본 페이지의 요소를 누릅니다."""
        async with self._busy:
            page = await self._current_page(create=False)
            target = page.locator(f'[{_REF_ATTRIBUTE}="{ref}"]')
            try:
                if await target.count() == 0:
                    raise WebBrowserError(_NO_ELEMENT)
                self._tab_opened.clear()
                try:
                    await target.first.click(timeout=_ACTION_SECONDS * MILLISECONDS)
                except PlaywrightTimeoutError as error:
                    # 다른 주소로 가는 링크가 미리보기 영상 같은 것에 가려졌으면 그 링크에 바로 누르기를
                    # 보냅니다. 가린 것을 누르지 않고, 본 링크 자체를 누르는 것이라 결과가 같습니다.
                    if not await target.first.evaluate(_IS_NAVIGATING_LINK):
                        raise WebBrowserError(_NOT_DONE) from error
                    await target.first.dispatch_event("click")
            except PlaywrightTimeoutError as error:
                raise WebBrowserError(_NOT_DONE) from error
            except PlaywrightError as error:
                raise translate_error(error) from error
            return await self._after_action()

    async def fill(self, ref: int, text: str, *, submit: bool) -> PageView:
        """마지막으로 본 페이지의 입력 칸에 글을 넣습니다."""
        async with self._busy:
            page = await self._current_page(create=False)
            target = page.locator(f'[{_REF_ATTRIBUTE}="{ref}"]')
            try:
                if await target.count() == 0:
                    raise WebBrowserError(_NO_ELEMENT)
                self._tab_opened.clear()
                await target.first.fill(text, timeout=_ACTION_SECONDS * MILLISECONDS)
                if submit:
                    await target.first.press("Enter", timeout=_ACTION_SECONDS * MILLISECONDS)
            except PlaywrightTimeoutError as error:
                raise WebBrowserError(_NOT_DONE) from error
            except PlaywrightError as error:
                raise translate_error(error) from error
            return await self._after_action()

    async def _after_action(self) -> PageView:
        """누르거나 넣은 뒤, 페이지가 옮겨 갔으면 다 실릴 때까지 기다렸다가 다시 읽습니다."""
        # 새 탭이 열렸으면 그 탭이 조작하는 탭이 됩니다. 열리지 않으면 보던 탭에 그대로 있습니다.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._tab_opened.wait(), timeout=_NEW_TAB_SECONDS)
        page = await self._current_page(create=False)
        timeout_ms = self._settings.navigation_timeout_seconds * MILLISECONDS
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
            return await self._view(page)
        except PlaywrightTimeoutError as error:
            raise WebBrowserError(TIMED_OUT) from error
        except PlaywrightError as error:
            raise refusal_of(self._proxy, self._visited) or translate_error(error) from error

    async def aclose(self) -> None:
        """조작하는 창과 Playwright를 닫습니다. 프록시는 만든 쪽이 닫습니다."""
        async with self._busy:
            if self._context is not None:
                context = self._context
                self._forget()
                await context.close()
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None
