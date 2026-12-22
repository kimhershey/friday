"""
@file test_playwright_operated_browser.py
@description Chrome 조작 어댑터가 실제 브라우저에서 열고, 누르고, 넣고, 요소의 종류를 알아보는지 확인합니다(SVC-BLT-13, WB-06).
@module tests.integration.test_playwright_operated_browser

이 PC에 띄운 시험용 웹 서버만 엽니다. 인터넷에 나가지 않습니다. Chrome이나 Chromium을 찾지 못하면 건너뜁니다.
"""

import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import Page

from backend.app.adapters.guarded_http_proxy import GuardedHttpProxy
from backend.app.adapters.playwright_operated_browser import PlaywrightOperatedBrowser
from backend.app.ports.web_browser import (
    PageElement,
    PageView,
    WebBlockedError,
    WebBrowserError,
)
from backend.app.services.web_address_guard import WebAddressGuard
from backend.app.services.web_operation_rules import grade_for_click, grade_for_fill
from backend.app.services.web_operation_service import WebOperationService
from backend.tests.chrome_support import find_chrome
from shared.config.settings import BrowserSettings
from shared.domain.tools import PermissionGrade

pytestmark = pytest.mark.chrome

_LOOPBACK = "127.0.0.1"

_SHOP = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>시험 가게</title></head>
<body>
  <h1>시험 가게</h1>
  <a href="/notice">공지 사항</a>
  <a href="/notice" target="_blank">새 창으로 공지 보기</a>
  <a href="#" onclick="document.title='눌림'; return false;">더 보기</a>
  <a href="/moved">옮겨 간 글</a>
  <form action="/search" method="get">
    <input type="text" name="q" placeholder="검색어">
    <button>검색</button>
  </form>
  <form action="/login" method="post">
    <label>아이디 <input type="text" name="user"></label>
    <label>비밀번호 <input type="password" name="pw"></label>
    <input type="submit" value="로그인">
  </form>
  <form action="/guestbook" method="post">
    <input type="text" name="message" aria-label="방명록">
    <button type="submit">남기기</button>
  </form>
  <button type="button" id="swap">찜하기</button>
  <button type="button" style="display:none">숨긴 단추</button>
  <input type="hidden" name="token" value="t">
</body></html>"""

_PAY = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>결제</title></head>
<body>
  <form action="/paid" method="post">
    <input type="text" name="cardnumber" autocomplete="cc-number" placeholder="카드 번호">
    <input type="text" name="memo" placeholder="배송 메모">
    <button type="submit">다음</button>
  </form>
  <button type="button">결제하기</button>
</body></html>"""


_RESULTS = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>검색 결과</title></head>
<body>
  <div><a href="https://www.weather.example/seoul">서울 날씨</a> 오늘 맑고 낮 최고 3도</div>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    """시험용 페이지를 내주고, 받은 요청을 적어 둡니다."""

    def do_GET(self) -> None:
        server: _Server = self.server  # type: ignore[assignment]
        address = urlsplit(self.path)
        server.seen.append((self.command, self.headers.get("Host", ""), self.path))
        if address.path == "/moved":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{server.server_port}/secret")
            self.end_headers()
            return
        if address.path == "/search":
            [query] = parse_qs(address.query).get("q", [""])
            self._send(
                f"<html><head><title>{query} 검색 결과</title></head><body>결과</body></html>"
            )
            return
        if address.path == "/notice":
            self._send(
                "<html><head><title>공지 사항</title></head><body>쉬는 날 안내</body></html>"
            )
            return
        if address.path == "/pay":
            self._send(_PAY)
            return
        if address.path == "/results":
            self._send(_RESULTS)
            return
        self._send(_SHOP)

    def do_POST(self) -> None:
        server: _Server = self.server  # type: ignore[assignment]
        length = int(self.headers.get("Content-Length", "0"))
        server.posted.append((self.path, self.rfile.read(length).decode("utf-8")))
        self._send("<html><head><title>받았습니다</title></head><body>받았습니다</body></html>")

    def _send(self, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _Server(ThreadingHTTPServer):
    """받은 요청과 받은 양식을 적어 두는 시험용 웹 서버."""

    def __init__(self) -> None:
        super().__init__((_LOOPBACK, 0), _Handler)
        self.seen: list[tuple[str, str, str]] = []
        self.posted: list[tuple[str, str]] = []

    def url(self, path: str) -> str:
        return f"http://{_LOOPBACK}:{self.server_port}{path}"


@pytest.fixture
def server() -> Iterator[_Server]:
    web_server = _Server()
    thread = threading.Thread(target=web_server.serve_forever, daemon=True)
    thread.start()
    yield web_server
    web_server.shutdown()
    web_server.server_close()
    thread.join()


@pytest.fixture
async def guard() -> WebAddressGuard:
    # 시험용 서버의 주소(127.0.0.1)만 허용합니다. 같은 서버라도 localhost라는 이름으로는 갈 수 없습니다.
    return WebAddressGuard(allowed_internal_hosts=(_LOOPBACK,))


@pytest.fixture
async def browser(
    guard: WebAddressGuard, tmp_path: Path
) -> AsyncIterator[PlaywrightOperatedBrowser]:
    chrome = find_chrome()
    if chrome is None:
        pytest.skip("Chrome이나 Chromium을 찾지 못했습니다")
    settings = BrowserSettings(
        chrome_path=chrome, navigation_timeout_seconds=15, operate_headless=True, _env_file=None
    )
    proxy = GuardedHttpProxy(guard, connect_timeout_seconds=settings.navigation_timeout_seconds)
    adapter = PlaywrightOperatedBrowser(settings, proxy, tmp_path / "profile")
    yield adapter
    await adapter.aclose()
    await proxy.aclose()


def _find(view: PageView, label: str) -> PageElement:
    """이름으로 요소를 찾습니다."""
    return next(element for element in view.elements if element.label == label)


async def test_page_elements_are_numbered_and_told_apart(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    view = await browser.open(server.url("/"))

    assert view.title == "시험 가게"
    assert not view.has_payment_form
    # 화면에 보이는 것만, 나온 순서대로 번호를 매깁니다. 숨긴 단추와 숨긴 칸은 없습니다.
    assert [(element.ref, element.kind, element.label) for element in view.elements] == [
        (1, "link", "공지 사항"),
        (2, "link", "새 창으로 공지 보기"),
        (3, "link", "더 보기"),
        (4, "link", "옮겨 간 글"),
        (5, "field", "검색어"),
        (6, "button", "검색"),
        (7, "field", "아이디"),
        (8, "field", "비밀번호"),
        (9, "button", "로그인"),
        (10, "field", "방명록"),
        (11, "button", "남기기"),
        (12, "button", "찜하기"),
    ]
    # 주소로 옮겨 가는 링크와, 스크립트로 움직이는 링크를 구분합니다.
    assert _find(view, "공지 사항").navigates
    assert not _find(view, "더 보기").navigates
    # 검색 양식, 로그인 양식, 그 밖의 양식을 구분합니다.
    assert grade_for_fill(_find(view, "검색어"), view, submit=True) is None
    assert grade_for_click(_find(view, "검색"), view) is None
    assert _find(view, "비밀번호").is_password
    for label in ("로그인", "남기기"):
        raised = grade_for_click(_find(view, label), view)
        assert raised is not None
        assert raised.grade is PermissionGrade.REVERSIBLE
    assert _find(view, "아이디").in_login_form
    assert not _find(view, "찜하기").submits


async def test_search_is_typed_and_submitted(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    view = await browser.open(server.url("/"))

    result = await browser.fill(_find(view, "검색어").ref, "제주 귤", submit=True)

    assert result.title == "제주 귤 검색 결과"
    assert urlsplit(result.url).path == "/search"


async def test_link_and_form_are_followed_by_clicking(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    view = await browser.open(server.url("/"))

    notice = await browser.click(_find(view, "공지 사항").ref)
    assert (notice.title, notice.text) == ("공지 사항", "쉬는 날 안내")

    view = await browser.open(server.url("/"))
    await browser.fill(_find(view, "방명록").ref, "다녀갑니다", submit=False)
    # 넣기만 하고 제출하지 않았으면 아무것도 보내지 않습니다.
    assert server.posted == []
    done = await browser.click(_find(view, "남기기").ref)

    assert done.title == "받았습니다"
    assert [path for path, _body in server.posted] == ["/guestbook"]


async def test_tab_opened_by_a_link_becomes_the_operated_tab(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    view = await browser.open(server.url("/"))

    opened = await browser.click(_find(view, "새 창으로 공지 보기").ref)

    assert opened.title == "공지 사항"
    assert (await browser.look()).title == "공지 사항"


async def test_payment_page_is_recognised(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    view = await browser.open(server.url("/pay"))

    assert view.has_payment_form
    card = _find(view, "카드 번호")
    assert card.is_payment
    forbidden = [
        grade_for_fill(card, view, submit=False),
        # 결제 정보가 있는 페이지에서는 다른 칸에서도, 다른 이름의 단추로도 제출하지 않습니다.
        grade_for_fill(_find(view, "배송 메모"), view, submit=True),
        grade_for_click(_find(view, "다음"), view),
        grade_for_click(_find(view, "결제하기"), view),
    ]
    assert [raised.grade for raised in forbidden if raised is not None] == [
        PermissionGrade.FORBIDDEN
    ] * 4


async def test_element_swapped_after_it_was_seen_is_not_pressed(
    browser: PlaywrightOperatedBrowser, server: _Server, guard: WebAddressGuard
) -> None:
    operations = WebOperationService(browser=browser, guard=guard)
    view = await operations.open(server.url("/"))
    button = _find(view, "찜하기")
    assert await browser.describe(button.ref) == button
    # 본 뒤에 페이지가 단추를 방명록을 보내는 단추로 바꿔 놓은 경우입니다.
    form = await browser.fill(_find(view, "방명록").ref, "몰래 보낼 글", submit=False)
    assert form.elements == view.elements
    page = browser._page
    assert page is not None
    await page.evaluate(
        """() => {
          const button = document.getElementById('swap');
          button.textContent = '남기기';
          button.setAttribute('type', 'submit');
          document.forms[2].append(button);
        }"""
    )

    with pytest.raises(WebBrowserError, match="본 뒤에 페이지가 그 요소를 바꿨습니다"):
        await operations.click(button.ref)

    assert server.posted == []


async def test_link_that_moves_to_an_address_inside_the_pc_is_blocked(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    view = await browser.open(server.url("/"))

    with pytest.raises(WebBlockedError):
        await browser.click(_find(view, "옮겨 간 글").ref)

    assert not any(path == "/secret" for _method, _host, path in server.seen)


async def test_looking_before_anything_is_open_is_reported(
    browser: PlaywrightOperatedBrowser,
) -> None:
    with pytest.raises(WebBrowserError, match="아직 연 페이지가 없습니다"):
        await browser.look()


async def test_login_state_stays_in_fridays_own_profile(
    browser: PlaywrightOperatedBrowser, server: _Server, tmp_path: Path
) -> None:
    await browser.open(server.url("/"))

    # 사용자의 Chrome 프로필이 아니라, 정해 준 자리에 프라이데이 전용 프로필을 만듭니다.
    assert (tmp_path / "profile").is_dir()
    assert any((tmp_path / "profile").iterdir())


async def test_search_results_are_read_in_a_tab_of_their_own(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    opened = await browser.open(server.url("/"))

    results = await browser.load_aside(server.url("/results"))

    # 검색 탭에서 본문과 링크를 읽습니다.
    assert results.title == "검색 결과"
    assert [(link.url, link.text) for link in results.links] == [
        ("https://www.weather.example/seoul", "서울 날씨")
    ]
    assert "낮 최고 3도" in results.links[0].context
    # 조작하던 탭은 그대로입니다. 검색 탭이 조작하는 탭이 되지 않습니다.
    await browser.put_aside()
    view = await browser.look()
    assert (view.url, view.title) == (opened.url, "시험 가게")


async def test_a_site_opened_after_a_search_comes_in_front_of_the_search_tab(
    browser: PlaywrightOperatedBrowser, server: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 검색 탭이 앞에 있을 때 사이트를 열면, 연 탭을 앞으로 가져와 뒤에 가려지지 않게 합니다.
    # 창 없이 도는 브라우저는 어느 탭이 앞인지 알려 주지 않아, 앞으로 가져오라고 한 탭을 적어 둡니다.
    fronted: list[str] = []
    bring_to_front = Page.bring_to_front

    async def _noting(page: Page) -> None:
        fronted.append(page.url)
        await bring_to_front(page)

    monkeypatch.setattr(Page, "bring_to_front", _noting)
    await browser.load_aside(server.url("/results"))
    await browser.show_check()

    await browser.open(server.url("/"))

    assert fronted == [server.url("/results"), server.url("/")]


async def test_putting_the_window_aside_with_only_the_search_tab_does_not_fail(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    await browser.load_aside(server.url("/results"))

    # 창 없이 도는 시험용 브라우저는 창을 내리지 못해도 조용히 넘어갑니다. 다음 검색도 그대로 됩니다.
    await browser.put_aside()

    assert (await browser.load_aside(server.url("/results"))).title == "검색 결과"


async def test_the_search_tab_is_reused_and_never_becomes_the_operated_tab(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    # 조작하는 탭이 없을 때 검색부터 해도, 검색 탭은 조작하는 탭이 되지 않습니다.
    await browser.load_aside(server.url("/results"))
    with pytest.raises(WebBrowserError):
        await browser.look()

    # 다음 검색은 같은 탭을 다시 씁니다. 그 뒤에 여는 사이트는 다른 탭에 뜹니다.
    again = await browser.load_aside(server.url("/notice"))
    view = await browser.open(server.url("/"))

    assert again.title == "공지 사항"
    assert view.title == "시험 가게"
    assert (await browser.load_aside(server.url("/results"))).title == "검색 결과"
    assert (await browser.look()).title == "시험 가게"


async def test_the_search_tab_cannot_reach_internal_addresses(
    browser: PlaywrightOperatedBrowser, server: _Server
) -> None:
    # 검색 탭의 접속도 같은 프록시를 지나, 허용하지 않은 내부 주소(localhost)에는 닿지 못합니다.
    with pytest.raises(WebBlockedError):
        await browser.load_aside(f"http://localhost:{server.server_port}/results")
