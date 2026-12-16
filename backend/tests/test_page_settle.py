"""
@file test_page_settle.py
@description 페이지를 읽기 전에 나머지 내용이 실리기를 기다리는 방식을 확인합니다.
@module backend.tests.test_page_settle
"""

from typing import Any, cast

from playwright.async_api import Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from backend.app.adapters.playwright_web_browser import settle


class _FakePage:
    """기다린 것을 적어 두는 페이지. 정한 단계에서 시간이 다 되게 할 수 있습니다."""

    def __init__(self, *, load_times_out: bool = False, content_times_out: bool = False) -> None:
        self.waited: list[str] = []
        self._load_times_out = load_times_out
        self._content_times_out = content_times_out

    async def wait_for_load_state(self, state: str, **_: Any) -> None:
        self.waited.append(f"load:{state}")
        if self._load_times_out:
            raise PlaywrightTimeoutError("load")

    async def wait_for_function(self, expression: str, **_: Any) -> None:
        self.waited.append("content")
        if self._content_times_out:
            raise PlaywrightTimeoutError("content")


async def test_a_page_drawn_by_script_is_given_time_to_draw_its_content() -> None:
    page = _FakePage()

    await settle(cast(Page, page))

    # load 뒤에도 스크립트가 본문을 그리는 사이트(유튜브 검색 결과)를 위해 본문이 생기기를 기다립니다.
    assert page.waited == ["load:load", "content"]


async def test_reading_goes_on_when_waiting_runs_out() -> None:
    slow_load = _FakePage(load_times_out=True)
    no_content = _FakePage(content_times_out=True)

    await settle(cast(Page, slow_load))
    await settle(cast(Page, no_content))

    # 다 실리지 않아도 읽은 데까지 씁니다.
    assert slow_load.waited == ["load:load"]
    assert no_content.waited == ["load:load", "content"]
