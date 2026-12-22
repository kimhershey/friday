"""
@file test_web_tools.py
@description 웹 검색 도구와 웹 페이지 읽기 도구가 결과, 출처, 실패를 어떻게 돌려주는지 확인합니다(WB-01, 02, 04).
@module backend.tests.test_web_tools

시험용 브라우저를 써서 인터넷에 나가지 않습니다.
"""

import ipaddress
from datetime import UTC, datetime

import pytest

from backend.app.ports.web_browser import (
    LoadedPage,
    WebBrowserError,
    WebBrowserUnavailableError,
    WebHostNotFoundError,
    WebOfflineError,
)
from backend.app.services.web_address_guard import IpAddress, WebAddressGuard
from backend.app.services.web_service import WebService
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.web_tools import ReadWebPageTool, WebSearchTool
from backend.tests.web_fakes import (
    SEARCH_URL_PREFIX,
    FakeSearchWindow,
    FakeWebBrowser,
    result_page,
)
from harness.messages import SourceRef
from shared.config.settings import BrowserSettings
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel

_NOW = datetime(2026, 12, 1, 6, 30, tzinfo=UTC)
_CONTEXT = ToolContext(turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=_NOW)
_SEARCH_URL = f"{SEARCH_URL_PREFIX}%EC%84%9C%EC%9A%B8+%EB%82%A0%EC%94%A8"
_PAGE_URL = "https://www.weather.go.kr/w/index.do"


async def _resolve(host: str) -> tuple[IpAddress, ...]:
    """시험용 이름 풀이. intranet.test만 사설 대역입니다."""
    address = "192.168.0.7" if host == "intranet.test" else "93.184.215.14"
    return (ipaddress.ip_address(address),)


def _service(
    browser: FakeWebBrowser, window: FakeSearchWindow | None = None, **overrides: int
) -> WebService:
    settings = BrowserSettings(**overrides, _env_file=None)  # type: ignore[arg-type]
    guard = WebAddressGuard(allowed_internal_hosts=(), resolver=_resolve)
    return WebService(browser=browser, guard=guard, settings=settings, search_window=window)


def _search_tool(
    browser: FakeWebBrowser, window: FakeSearchWindow | None = None, **overrides: int
) -> WebSearchTool:
    return WebSearchTool(web=_service(browser, window, **overrides), timezone="Asia/Seoul")


def _read_tool(browser: FakeWebBrowser, **overrides: int) -> ReadWebPageTool:
    return ReadWebPageTool(web=_service(browser, None, **overrides))


def test_web_tools_are_lookups_that_read_external_content() -> None:
    browser = FakeWebBrowser()

    for spec in (_search_tool(browser).spec, _read_tool(browser).spec):
        assert spec.base_grade is PermissionGrade.READ
        assert spec.location is ExecutionLocation.CHROME
        # 결과를 믿지 않는 자료로 넘기고, 그 뒤의 가벼운 변경에 확인을 받게 하는 표시입니다(WB-05).
        assert spec.reads_external is True


async def test_search_returns_numbered_results_with_the_time_and_the_sources() -> None:
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = result_page(
        _SEARCH_URL,
        ("서울 날씨 - 기상청 날씨누리", _PAGE_URL, "오늘 맑고 낮 최고 3도"),
        ("내일 한파 - 예시뉴스", "https://news.example.org/a/1", ""),
    )

    output = await _search_tool(browser).run({"query": "서울 날씨"}, _CONTEXT)

    assert output.text == (
        "검색어: 서울 날씨\n"
        "검색한 시각: 2026-12-01 15:30\n"
        "\n"
        "1. 서울 날씨 - 기상청 날씨누리\n"
        f"   주소: {_PAGE_URL}\n"
        "   요약: 오늘 맑고 낮 최고 3도\n"
        "2. 내일 한파 - 예시뉴스\n"
        "   주소: https://news.example.org/a/1\n"
        "\n"
        "자세한 내용이 필요하면 read_web_page로 주소를 열어 읽으세요."
    )
    assert output.summary == "결과 2건"
    assert output.sources == (
        SourceRef(title="서울 날씨 - 기상청 날씨누리", url=_PAGE_URL),
        SourceRef(title="내일 한파 - 예시뉴스", url="https://news.example.org/a/1"),
    )
    assert browser.loaded == [_SEARCH_URL]


async def test_search_keeps_the_result_limit() -> None:
    browser = FakeWebBrowser()
    hits = [(f"결과 {index}", f"https://example.org/{index}", "") for index in range(9)]
    browser.pages[_SEARCH_URL] = result_page(_SEARCH_URL, *hits)

    output = await _search_tool(browser, search_result_limit=3).run(
        {"query": "서울 날씨"}, _CONTEXT
    )

    assert len(output.sources) == 3


async def test_search_without_results_says_so() -> None:
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = result_page(_SEARCH_URL)

    output = await _search_tool(browser).run({"query": "서울 날씨"}, _CONTEXT)

    assert "검색 결과가 없습니다" in output.text
    assert output.sources == ()


async def test_search_blocked_by_a_human_check_is_not_reported_as_no_results() -> None:
    # 헤드리스 Chrome에는 DuckDuckGo가 결과 대신 사람 확인 화면을 보냅니다. "결과 없음"으로 넘기면
    # 모델이 검색어가 틀린 줄 알고 그만두므로, 막혔다고 알리고 브라우저로 사이트를 열게 합니다.
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = LoadedPage(
        url=_SEARCH_URL,
        title="DuckDuckGo",
        text=(
            "Unfortunately, bots use DuckDuckGo too.\n"
            "Please complete the following challenge to confirm this search was made by a human."
        ),
        links=(),
    )

    with pytest.raises(ToolError) as raised:
        await _search_tool(browser).run({"query": "서울 날씨"}, _CONTEXT)

    assert "자동 검색을 막아" in str(raised.value)
    assert "browser_open" in str(raised.value)


_HUMAN_CHECK = LoadedPage(
    url=_SEARCH_URL,
    title="DuckDuckGo",
    text="Please complete the following challenge to confirm this search was made by a human.",
    links=(),
)


async def test_search_opens_the_results_in_the_window_the_user_sees() -> None:
    # 보이는 Chrome 창이 있으면 검색 결과 페이지를 그 창의 검색 탭에서 엽니다(2026-12-20 사용자 결정).
    browser = FakeWebBrowser()
    window = FakeSearchWindow()
    window.pages[_SEARCH_URL] = result_page(
        _SEARCH_URL, ("서울 날씨 - 기상청 날씨누리", _PAGE_URL, "오늘 맑고 낮 최고 3도")
    )

    output = await _search_tool(browser, window).run({"query": "서울 날씨"}, _CONTEXT)

    assert "기상청 날씨누리" in output.text
    assert window.loaded == [_SEARCH_URL]
    assert browser.loaded == []
    # 결과를 읽은 뒤에는 창을 비켜 둡니다(2026-12-22 사용자 결정: 검색이 끝나면 내려 둠).
    assert (window.put_aside_count, window.shown_checks) == (1, 0)


async def test_a_human_check_in_the_window_is_left_for_the_user_to_solve() -> None:
    browser = FakeWebBrowser()
    window = FakeSearchWindow()
    window.pages[_SEARCH_URL] = _HUMAN_CHECK

    with pytest.raises(ToolError) as raised:
        await _search_tool(browser, window).run({"query": "서울 날씨"}, _CONTEXT)

    # 확인 화면은 사용자가 풉니다. 모델에는 대신 풀지 말고 사용자에게 알리라고 합니다.
    assert "Chrome 창에 띄워 두었습니다" in str(raised.value)
    assert "대신 누르거나 풀려고 하지 마세요" in str(raised.value)
    # 확인 화면이 보이도록 내려 둔 창을 펴서 앞에 두고, 비켜 두지 않습니다.
    assert (window.put_aside_count, window.shown_checks) == (0, 1)
    assert browser.loaded == []


async def test_search_falls_back_to_the_hidden_browser_when_the_window_cannot_be_used() -> None:
    # 로그인 창이 열려 있거나 창을 띄우지 못하면 전처럼 창 없이 검색합니다.
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = result_page(
        _SEARCH_URL, ("서울 날씨 - 기상청 날씨누리", _PAGE_URL, "오늘 맑고 낮 최고 3도")
    )
    window = FakeSearchWindow()
    window.pages[_SEARCH_URL] = WebBrowserUnavailableError("로그인 창이 열려 있음")

    output = await _search_tool(browser, window).run({"query": "서울 날씨"}, _CONTEXT)

    assert "기상청 날씨누리" in output.text
    assert browser.loaded == [_SEARCH_URL]


async def test_search_stays_hidden_when_the_window_search_is_turned_off() -> None:
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = result_page(
        _SEARCH_URL, ("서울 날씨 - 기상청 날씨누리", _PAGE_URL, "오늘 맑고 낮 최고 3도")
    )
    window = FakeSearchWindow()

    await _search_tool(browser, window, search_in_window=False).run(
        {"query": "서울 날씨"}, _CONTEXT
    )

    assert window.loaded == []
    assert browser.loaded == [_SEARCH_URL]


@pytest.mark.parametrize("error", [WebOfflineError("끊김"), WebHostNotFoundError("이름 없음")])
async def test_search_in_the_window_while_offline_tells_the_model_not_to_guess(
    error: WebBrowserError,
) -> None:
    window = FakeSearchWindow()
    window.pages[_SEARCH_URL] = error

    with pytest.raises(ToolError) as raised:
        await _search_tool(FakeWebBrowser(), window).run({"query": "서울 날씨"}, _CONTEXT)

    assert "인터넷에 연결되어 있지 않아" in str(raised.value)


@pytest.mark.parametrize("error", [WebOfflineError("끊김"), WebHostNotFoundError("이름 없음")])
async def test_search_while_offline_tells_the_model_not_to_guess(error: WebBrowserError) -> None:
    # 검색 엔진의 이름을 찾지 못하는 것도 인터넷이 끊긴 것으로 봅니다(WB-04).
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = error

    with pytest.raises(ToolError) as raised:
        await _search_tool(browser).run({"query": "서울 날씨"}, _CONTEXT)

    assert "인터넷에 연결되어 있지 않아" in str(raised.value)
    assert "짐작으로 답을 대신하지 마세요" in str(raised.value)


async def test_missing_chrome_is_reported() -> None:
    browser = FakeWebBrowser()
    browser.pages[_SEARCH_URL] = WebBrowserUnavailableError("없음")

    with pytest.raises(ToolError, match="Chrome"):
        await _search_tool(browser).run({"query": "서울 날씨"}, _CONTEXT)


async def test_page_is_read_with_its_title_and_becomes_the_source() -> None:
    browser = FakeWebBrowser()
    browser.pages[_PAGE_URL] = LoadedPage(
        url=_PAGE_URL, title=" 서울 날씨 - 기상청 ", text="  오늘 맑음  \n\n\n 낮 최고 3도 \n"
    )

    output = await _read_tool(browser).run({"url": _PAGE_URL}, _CONTEXT)

    assert output.text == f"제목: 서울 날씨 - 기상청\n주소: {_PAGE_URL}\n\n오늘 맑음\n낮 최고 3도"
    assert output.sources == (SourceRef(title="서울 날씨 - 기상청", url=_PAGE_URL),)


async def test_long_page_is_cut_and_marked() -> None:
    browser = FakeWebBrowser()
    browser.pages[_PAGE_URL] = LoadedPage(url=_PAGE_URL, title="긴 글", text="나" * 2000)

    output = await _read_tool(browser, page_max_characters=500).run({"url": _PAGE_URL}, _CONTEXT)

    assert output.text.count("나") == 500
    assert output.text.endswith("(페이지가 길어 앞부분만 읽었습니다.)")


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:8101/v1/models", "http://intranet.test/wiki", "file:///C:/secret.txt"],
)
async def test_internal_addresses_are_never_opened(url: str) -> None:
    browser = FakeWebBrowser()

    with pytest.raises(ToolError):
        await _read_tool(browser).run({"url": url}, _CONTEXT)

    assert browser.loaded == []


async def test_site_that_is_not_found_is_reported_without_claiming_offline() -> None:
    browser = FakeWebBrowser()
    browser.pages[_PAGE_URL] = WebHostNotFoundError("이름 없음")

    with pytest.raises(ToolError, match="사이트를 찾지 못했습니다"):
        await _read_tool(browser).run({"url": _PAGE_URL}, _CONTEXT)


async def test_summaries_name_what_is_looked_up() -> None:
    browser = FakeWebBrowser()

    search = await _search_tool(browser).summarize({"query": "서울  날씨"})
    read = await _read_tool(browser).summarize({"url": _PAGE_URL})

    assert (search.title, search.target) == ("웹 검색", "서울 날씨")
    assert (read.title, read.target) == ("웹 페이지 읽기", _PAGE_URL)
