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
from pathlib import Path
from typing import Any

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
    refusal_of,
    settle,
    translate_error,
)
from backend.app.ports.web_browser import (
    PageElement,
    PageView,
    WebBrowserError,
    WebBrowserUnavailableError,
)
from shared.config.settings import BrowserSettings

logger = logging.getLogger(__name__)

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
  return {
    text: document.body ? document.body.innerText : '',
    elements,
    has_payment_form: hasPaymentForm,
  };
}
"""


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
        self, settings: BrowserSettings, proxy: GuardedHttpProxy, profile_dir: Path
    ) -> None:
        """
        @param settings: 브라우저의 위치와 시간 제한
        @param proxy: Chrome의 모든 접속이 지나는 프록시
        @param profile_dir: 프라이데이 전용 Chrome 프로필을 둘 곳
        """
        self._settings = settings
        self._proxy = proxy
        self._profile_dir = profile_dir
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._visited: list[str] = []
        self._tab_opened = asyncio.Event()
        # 창 하나를 차례로 쓰도록, 조작은 한 번에 하나만 합니다.
        self._busy = asyncio.Lock()

    async def _ensure_context(self) -> BrowserContext:
        """조작하는 창이 없으면(사용자가 닫은 경우 포함) 띄웁니다."""
        if self._context is not None:
            return self._context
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

    def _adopt(self, page: Page) -> None:
        """이 탭을 조작하는 탭으로 삼고, 탭이 옮겨 가는 주소를 적기 시작합니다."""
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
        open_pages = [page for page in context.pages if not page.is_closed()]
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
        title = await page.title()
        content = await page.evaluate(_SNAPSHOT, None)
        elements = tuple(_element(int(item["ref"]), item) for item in content.get("elements") or ())
        return PageView(
            url=page.url,
            title=title,
            text=str(content.get("text") or ""),
            elements=elements,
            has_payment_form=bool(content.get("has_payment_form")),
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
            return await self._view(page)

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
                await target.first.click(timeout=_ACTION_SECONDS * MILLISECONDS)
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
