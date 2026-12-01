"""
@file test_playwright_web_browser.py
@description Chrome 어댑터가 실제 브라우저로 페이지를 읽고, 내부 주소로 가는 요청을 막는지 확인합니다(SVC-BLT-13).
@module tests.integration.test_playwright_web_browser

이 PC에 띄운 시험용 웹 서버만 엽니다. 인터넷에 나가지 않습니다. Chrome이나 Chromium을 찾지 못하면 건너뜁니다.
실행 파일은 환경변수 FRIDAY_TEST_CHROME_PATH로 줄 수 있습니다.
"""

import os
import shutil
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from backend.app.adapters.playwright_web_browser import PlaywrightWebBrowser
from backend.app.ports.web_browser import (
    WebBlockedError,
    WebBrowserError,
    WebBrowserUnavailableError,
)
from backend.app.services.web_address_guard import WebAddressGuard
from backend.app.services.web_search_results import extract_results
from shared.config.settings import BrowserSettings

pytestmark = pytest.mark.chrome

_LOOPBACK = "127.0.0.1"
_CHROME_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
_PRELOADED_CHROMIUM = Path("/opt/pw-browsers/chromium")

_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>서울 날씨 - 시험 기상청</title></head>
<body>
  <h1>오늘의 날씨</h1>
  <p id="late"></p>
  <p style="display:none">숨긴 글</p>
  <a href="/other">다른 글 보기</a>
  <script src="http://localhost:{port}/track.js"></script>
  <script>document.getElementById('late').textContent = '낮 최고 3도';</script>
</body></html>"""

_RESULTS = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>검색 결과</title></head>
<body>
  <a href="/settings">설정</a>
  <div class="result">
    <h2><a href="https://www.weather.example.org/seoul">서울 날씨 - 예시 기상청</a></h2>
    <span>오늘 맑고 낮 최고 3도, 밤부터 기온이 크게 떨어지겠습니다.</span>
  </div>
  <div class="result">
    <h2><a href="/l/?uddg=https%3A%2F%2Fnews.example.net%2Fa%2F1">내일 한파 - 예시뉴스</a></h2>
    <span>내일 아침 서울의 기온이 영하 9도까지 내려갑니다. 건강 관리에 유의하세요.</span>
  </div>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    """시험용 페이지를 내주고, 받은 요청을 적어 둡니다."""

    def do_GET(self) -> None:
        server: _Server = self.server  # type: ignore[assignment]
        server.seen.append((self.headers.get("Host", ""), self.path))
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{server.server_port}/secret")
            self.end_headers()
            return
        if self.path == "/track.js":
            self._send("document.body.append('LEAKED');", "application/javascript")
            return
        if self.path == "/results":
            self._send(_RESULTS, "text/html; charset=utf-8")
            return
        if self.path == "/secret":
            self._send("<html><body>비밀</body></html>", "text/html; charset=utf-8")
            return
        self._send(_PAGE.replace("{port}", str(server.server_port)), "text/html; charset=utf-8")

    def _send(self, body: str, content_type: str) -> None:
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _Server(ThreadingHTTPServer):
    """받은 요청의 (Host, 경로)를 적어 두는 시험용 웹 서버."""

    def __init__(self) -> None:
        super().__init__((_LOOPBACK, 0), _Handler)
        self.seen: list[tuple[str, str]] = []

    def url(self, path: str) -> str:
        return f"http://{_LOOPBACK}:{self.server_port}{path}"


def _find_chrome() -> Path | None:
    """시험에 쓸 Chrome이나 Chromium의 실행 파일을 찾습니다."""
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
async def browser() -> AsyncIterator[PlaywrightWebBrowser]:
    chrome = _find_chrome()
    if chrome is None:
        pytest.skip("Chrome이나 Chromium을 찾지 못했습니다")
    settings = BrowserSettings(chrome_path=chrome, navigation_timeout_seconds=15, _env_file=None)
    # 시험용 서버의 주소(127.0.0.1)만 허용합니다. 같은 서버라도 localhost라는 이름으로는 갈 수 없습니다.
    guard = WebAddressGuard(allowed_internal_hosts=(_LOOPBACK,))
    adapter = PlaywrightWebBrowser(settings, guard)
    yield adapter
    await adapter.aclose()


async def test_page_is_read_as_the_user_would_see_it(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    page = await browser.load(server.url("/page"))

    assert page.url == server.url("/page")
    assert page.title == "서울 날씨 - 시험 기상청"
    # 스크립트가 채운 글은 읽고, 화면에 보이지 않는 글은 읽지 않습니다.
    assert "오늘의 날씨" in page.text
    assert "낮 최고 3도" in page.text
    assert "숨긴 글" not in page.text
    assert [(link.url, link.text) for link in page.links] == [
        (server.url("/other"), "다른 글 보기")
    ]


async def test_requests_to_internal_addresses_from_inside_a_page_are_cut(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    page = await browser.load(server.url("/page"))

    # 페이지가 부른 내부 주소의 스크립트는 받지 않았고, 서버에도 닿지 않았습니다.
    assert "LEAKED" not in page.text
    assert ("/track.js") not in [path for _host, path in server.seen]


async def test_page_that_moves_to_an_internal_address_is_blocked(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    with pytest.raises(WebBlockedError):
        await browser.load(server.url("/moved"))

    assert "/secret" not in [path for _host, path in server.seen]


async def test_search_results_are_picked_from_a_result_page(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    page = await browser.load(server.url("/results"))

    hits = extract_results(page.links, engine_url=server.url("/results"), limit=5)

    assert [(hit.title, hit.url) for hit in hits] == [
        ("서울 날씨 - 예시 기상청", "https://www.weather.example.org/seoul"),
        ("내일 한파 - 예시뉴스", "https://news.example.net/a/1"),
    ]
    assert hits[0].snippet == "오늘 맑고 낮 최고 3도, 밤부터 기온이 크게 떨어지겠습니다."
    assert hits[1].snippet.startswith("내일 아침 서울의 기온이 영하 9도까지")


async def test_site_that_does_not_answer_is_an_error(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    closed_port_url = server.url("/page")
    server.shutdown()
    server.server_close()

    with pytest.raises(WebBrowserError):
        await browser.load(closed_port_url)


async def test_address_that_was_never_allowed_is_blocked_even_when_asked_directly(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    # 서비스가 먼저 걸러 내지만, 어댑터만 써도 프록시가 막습니다.
    with pytest.raises(WebBlockedError):
        await browser.load(f"http://localhost:{server.server_port}/secret")

    assert server.seen == []


async def test_secure_address_inside_the_pc_is_blocked_at_the_tunnel(
    browser: PlaywrightWebBrowser, server: _Server
) -> None:
    with pytest.raises(WebBlockedError):
        await browser.load(f"https://localhost:{server.server_port}/secret")

    assert server.seen == []


async def test_browser_that_cannot_start_is_reported() -> None:
    settings = BrowserSettings(chrome_path=Path("/no/such/chrome"), _env_file=None)
    adapter = PlaywrightWebBrowser(settings, WebAddressGuard(allowed_internal_hosts=()))

    with pytest.raises(WebBrowserUnavailableError):
        await adapter.load("https://example.org/")
    await adapter.aclose()
