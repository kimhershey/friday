"""
@file test_browser_tools.py
@description Chrome 조작 도구가 페이지를 어떻게 돌려주고, 무엇을 승인으로 올리고, 무엇을 하지 않는지 확인합니다(WB-06).
@module backend.tests.test_browser_tools

시험용 조작 브라우저를 써서 Chrome을 띄우지 않습니다.
"""

import ipaddress
from datetime import UTC, datetime
from typing import Any

import pytest

from backend.app.ports.web_browser import PageElement, PageView, WebBrowserError, WebOfflineError
from backend.app.services.tool_grading import EXTERNAL_CONTENT_REASON, decide_grade
from backend.app.services.web_address_guard import IpAddress, WebAddressGuard
from backend.app.services.web_operation_rules import REASON_LOGIN, REASON_PAYMENT
from backend.app.services.web_operation_service import WebOperationService
from backend.app.tools.base import Tool, ToolContext, ToolError
from backend.app.tools.browser_tools import (
    BrowserClickTool,
    BrowserLookTool,
    BrowserOpenTool,
    BrowserTypeTool,
)
from backend.tests.web_fakes import FakeOperatedBrowser
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel

_NOW = datetime(2026, 12, 1, 6, 30, tzinfo=UTC)
_CONTEXT = ToolContext(turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=_NOW)
_SHOP_URL = "https://shop.example.org/"
_RESULT_URL = "https://shop.example.org/search?q=%EA%B7%A4"

_SHOP = PageView(
    url=_SHOP_URL,
    title="예시 가게",
    text="예시 가게에 오신 것을 환영합니다.\n\n오늘의 상품",
    elements=(
        PageElement(ref=1, kind="link", label="공지 사항", navigates=True),
        PageElement(ref=2, kind="field", label="검색어", is_search=True),
        PageElement(ref=3, kind="button", label="검색", is_search=True, submits=True),
        PageElement(ref=4, kind="field", label="아이디", in_login_form=True),
        PageElement(ref=5, kind="field", label="비밀번호", is_password=True, in_login_form=True),
        PageElement(ref=6, kind="button", label="로그인", submits=True, in_login_form=True),
        PageElement(ref=7, kind="button", label="바로 구매"),
        PageElement(ref=8, kind="button", label="더 보기"),
    ),
)
_RESULT = PageView(url=_RESULT_URL, title="귤 검색 결과", text="제주 귤 3kg")


async def _resolve(host: str) -> tuple[IpAddress, ...]:
    """시험용 이름 풀이. intranet.test만 사설 대역입니다."""
    address = "192.168.0.7" if host == "intranet.test" else "93.184.215.14"
    return (ipaddress.ip_address(address),)


def _operations(browser: FakeOperatedBrowser) -> WebOperationService:
    guard = WebAddressGuard(allowed_internal_hosts=(), resolver=_resolve)
    return WebOperationService(browser=browser, guard=guard)


async def _opened(browser: FakeOperatedBrowser) -> WebOperationService:
    """가게 페이지를 열어 둔 서비스를 만듭니다."""
    browser.pages[_SHOP_URL] = _SHOP
    operations = _operations(browser)
    await operations.open(_SHOP_URL)
    return operations


def test_browser_tools_run_in_chrome_and_read_external_content() -> None:
    operations = _operations(FakeOperatedBrowser())
    grades = [
        (BrowserOpenTool(operations=operations).spec, PermissionGrade.LIGHT),
        (BrowserLookTool(operations=operations).spec, PermissionGrade.READ),
        (BrowserClickTool(operations=operations).spec, PermissionGrade.LIGHT),
        (BrowserTypeTool(operations=operations).spec, PermissionGrade.LIGHT),
    ]

    for spec, grade in grades:
        assert spec.base_grade is grade
        assert spec.location is ExecutionLocation.CHROME
        assert spec.reads_external
        # 사용자가 보는 창을 움직이는 일이라, 사용자가 없는 무인 실행에서는 쓰지 않습니다.
        assert not spec.unattended_allowed


async def test_opening_a_site_returns_the_page_with_numbered_elements() -> None:
    browser = FakeOperatedBrowser(pages={_SHOP_URL: _SHOP})
    tool = BrowserOpenTool(operations=_operations(browser))

    summary = await tool.summarize({"url": _SHOP_URL})
    output = await tool.run({"url": _SHOP_URL}, _CONTEXT)

    assert (summary.title, summary.target) == ("사이트 열기", _SHOP_URL)
    assert browser.actions == [("open", _SHOP_URL)]
    assert output.summary == "예시 가게"
    assert output.text.startswith(f"제목: 예시 가게\n주소: {_SHOP_URL}\n\n[조작할 수 있는 요소]\n")
    assert '1. 링크 "공지 사항"' in output.text
    assert '2. 입력 칸 "검색어" (검색)' in output.text
    assert '5. 입력 칸 "비밀번호" (비밀번호)' in output.text
    assert '6. 단추 "로그인" (제출)' in output.text
    assert output.text.endswith("[본문]\n예시 가게에 오신 것을 환영합니다.\n오늘의 상품")


async def test_opening_an_address_inside_the_network_is_refused_before_chrome_moves() -> None:
    browser = FakeOperatedBrowser()
    tool = BrowserOpenTool(operations=_operations(browser))

    with pytest.raises(ToolError, match="내부"):
        await tool.run({"url": "http://intranet.test/admin"}, _CONTEXT)

    assert browser.actions == []


async def test_opening_while_offline_is_reported() -> None:
    browser = FakeOperatedBrowser(pages={_SHOP_URL: WebOfflineError("끊김")})
    tool = BrowserOpenTool(operations=_operations(browser))

    with pytest.raises(ToolError, match="인터넷에 연결되어 있지 않아"):
        await tool.run({"url": _SHOP_URL}, _CONTEXT)


async def test_looking_before_anything_is_open_is_reported() -> None:
    tool = BrowserLookTool(operations=_operations(FakeOperatedBrowser()))

    with pytest.raises(ToolError, match="연 페이지가 없습니다"):
        await tool.run({}, _CONTEXT)


async def test_moving_and_searching_stay_light_even_after_reading_a_page() -> None:
    browser = FakeOperatedBrowser(after={(_SHOP_URL, 2): _RESULT})
    operations = await _opened(browser)
    click = BrowserClickTool(operations=operations)
    typing = BrowserTypeTool(operations=operations)
    calls: list[tuple[Tool, dict[str, Any]]] = [
        (BrowserOpenTool(operations=operations), {"url": _RESULT_URL}),
        (click, {"element": 1}),
        (click, {"element": 3}),
        (typing, {"element": 2, "text": "귤", "submit": True}),
    ]

    # 페이지를 읽은 뒤이지만, 보는 화면을 옮기는 일은 확인 없이 합니다.
    for tool, arguments in calls:
        decision = decide_grade(tool, arguments, after_external_content=True)
        assert decision.grade is PermissionGrade.LIGHT

    output = await typing.run({"element": 2, "text": "귤", "submit": True}, _CONTEXT)
    assert browser.actions[-1] == ("fill", "2", "귤", "submit")
    assert output.text.startswith("제목: 귤 검색 결과")


async def test_other_clicks_and_typing_need_approval_after_reading_a_page() -> None:
    operations = await _opened(FakeOperatedBrowser())
    calls: list[tuple[Tool, dict[str, Any]]] = [
        (BrowserClickTool(operations=operations), {"element": 8}),
        (BrowserTypeTool(operations=operations), {"element": 4, "text": "friday"}),
    ]

    for tool, arguments in calls:
        assert decide_grade(tool, arguments, after_external_content=False).grade is (
            PermissionGrade.LIGHT
        )
        decision = decide_grade(tool, arguments, after_external_content=True)
        assert decision.grade is PermissionGrade.REVERSIBLE
        assert decision.reasons == (EXTERNAL_CONTENT_REASON,)


async def test_login_needs_approval_and_the_password_is_not_written_down() -> None:
    browser = FakeOperatedBrowser()
    operations = await _opened(browser)
    typing = BrowserTypeTool(operations=operations)
    arguments = {"element": 5, "text": "hunter2-secret"}

    decision = decide_grade(typing, arguments, after_external_content=False)
    summary = await typing.summarize(arguments)

    assert decision.grade is PermissionGrade.REVERSIBLE
    assert decision.reasons == (REASON_LOGIN,)
    assert summary.target == '입력 칸 "비밀번호"'
    assert "hunter2" not in f"{summary.title}{summary.target}{summary.detail}"
    assert "text" in typing.spec.secret_fields
    # 로그인 단추도 승인을 받습니다.
    click = BrowserClickTool(operations=operations)
    assert decide_grade(click, {"element": 6}, after_external_content=False).grade is (
        PermissionGrade.REVERSIBLE
    )


async def test_typed_text_is_shown_in_the_summary_when_it_is_not_a_password() -> None:
    operations = await _opened(FakeOperatedBrowser())
    typing = BrowserTypeTool(operations=operations)

    summary = await typing.summarize({"element": 2, "text": "제주 귤"})

    assert (summary.target, summary.detail) == ('입력 칸 "검색어"', "제주 귤")


async def test_payment_button_is_forbidden() -> None:
    operations = await _opened(FakeOperatedBrowser())
    click = BrowserClickTool(operations=operations)

    decision = decide_grade(click, {"element": 7}, after_external_content=False)

    assert decision.grade is PermissionGrade.FORBIDDEN
    assert decision.reasons == (REASON_PAYMENT,)


async def test_click_names_what_it_presses_and_returns_the_next_page() -> None:
    browser = FakeOperatedBrowser(after={(_SHOP_URL, 3): _RESULT})
    operations = await _opened(browser)
    click = BrowserClickTool(operations=operations)

    summary = await click.summarize({"element": 3})
    output = await click.run({"element": 3}, _CONTEXT)

    assert (summary.target, summary.detail) == ('단추 "검색"', _SHOP_URL)
    assert browser.actions[-1] == ("click", "3")
    assert output.text.startswith(f"제목: 귤 검색 결과\n주소: {_RESULT_URL}")
    # 옮겨 간 뒤에는 새 페이지의 번호를 씁니다. 앞 페이지의 번호는 통하지 않습니다.
    with pytest.raises(ToolError, match="그 번호의 요소가 없습니다"):
        await click.summarize({"element": 3})


@pytest.mark.parametrize(
    ("playing", "line"),
    [
        (True, "재생: 이 페이지에서 영상이나 소리가 재생 중입니다."),
        (False, "재생: 이 페이지의 영상은 재생 중이 아닙니다."),
        (None, None),
    ],
)
async def test_the_page_says_whether_its_video_is_playing(
    playing: bool | None, line: str | None
) -> None:
    video = PageView(url=_RESULT_URL, title="노래 영상", text="영상 설명", playing_media=playing)
    browser = FakeOperatedBrowser(after={(_SHOP_URL, 1): video})
    operations = await _opened(browser)

    output = await BrowserClickTool(operations=operations).run({"element": 1}, _CONTEXT)

    # 영상 링크를 누른 뒤 재생했다고 알려도 되는지 모델이 알 수 있게 합니다. 영상이 없으면 적지 않습니다.
    head = output.text.split("\n\n")[0].splitlines()
    assert head[2:] == ([line] if line is not None else [])


async def test_unknown_element_is_reported_and_nothing_is_pressed() -> None:
    browser = FakeOperatedBrowser()
    operations = await _opened(browser)
    click = BrowserClickTool(operations=operations)

    with pytest.raises(ToolError, match="그 번호의 요소가 없습니다"):
        await click.summarize({"element": 40})
    with pytest.raises(ToolError, match="그 번호의 요소가 없습니다"):
        await click.run({"element": 40}, _CONTEXT)

    assert browser.actions == [("open", _SHOP_URL)]


async def test_typing_into_something_that_is_not_a_field_is_reported() -> None:
    operations = await _opened(FakeOperatedBrowser())
    typing = BrowserTypeTool(operations=operations)

    with pytest.raises(ToolError, match="8번은 글을 넣는 칸이 아닙니다"):
        await typing.summarize({"element": 8, "text": "글"})


async def test_element_the_page_swapped_after_it_was_seen_is_not_pressed() -> None:
    browser = FakeOperatedBrowser()
    operations = await _opened(browser)
    click = BrowserClickTool(operations=operations)
    # 등급을 정한 뒤에 페이지가 "더 보기" 단추를 결제 단추로 바꿔 놓은 경우입니다.
    browser.swapped[8] = PageElement(ref=8, kind="button", label="결제하기")

    with pytest.raises(ToolError, match="본 뒤에 페이지가 그 요소를 바꿨습니다"):
        await click.run({"element": 8}, _CONTEXT)

    assert ("click", "8") not in browser.actions
    # 다시 보기 전에는 앞에서 본 번호를 쓰지 못합니다.
    with pytest.raises(ToolError, match="그 번호의 요소가 없습니다"):
        await click.summarize({"element": 1})


async def test_failed_click_comes_back_with_the_page_read_again() -> None:
    # 미리보기 영상이 가린 경우처럼 누르지 못하면, 옛 번호를 짐작하지 않도록 새 번호를 함께 돌려줍니다.
    browser = FakeOperatedBrowser(
        click_error=WebBrowserError(
            "요소를 누르거나 채우지 못했습니다. 가려져 있거나 쓸 수 없는 상태입니다."
        ),
        after_error=PageView(
            url=_RESULT_URL,
            title="귤 검색 결과",
            text="제주 귤 3kg",
            elements=(PageElement(ref=1, kind="link", label="제주 귤 3kg", navigates=True),),
        ),
    )
    operations = await _opened(browser)
    click = BrowserClickTool(operations=operations)

    output = await click.run({"element": 8}, _CONTEXT)

    assert output.is_error
    assert output.shows_page
    assert "가려져 있거나" in output.text
    assert "번호가 새로 매겨졌으니" in output.text
    assert '1. 링크 "제주 귤 3kg"' in output.text
    # 다시 읽은 페이지의 번호를 바로 쓸 수 있습니다.
    summary = await click.summarize({"element": 1})
    assert summary.target == '링크 "제주 귤 3kg"'


async def test_failed_click_while_offline_is_only_reported() -> None:
    browser = FakeOperatedBrowser(click_error=WebOfflineError("끊김"))
    operations = await _opened(browser)
    click = BrowserClickTool(operations=operations)

    with pytest.raises(ToolError):
        await click.run({"element": 8}, _CONTEXT)
