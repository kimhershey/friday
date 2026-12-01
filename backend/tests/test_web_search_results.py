"""
@file test_web_search_results.py
@description 검색 결과 페이지의 링크에서 검색 결과를 골라내는 규칙을 확인합니다.
@module backend.tests.test_web_search_results
"""

from backend.app.ports.web_browser import PageLink
from backend.app.services.web_search_results import (
    MAX_SNIPPET_CHARACTERS,
    SearchHit,
    extract_results,
)

_ENGINE = "https://html.duckduckgo.com/html/?q=%EC%84%9C%EC%9A%B8+%EB%82%A0%EC%94%A8"


def _extract(*links: PageLink, limit: int = 5, engine_url: str = _ENGINE) -> tuple[SearchHit, ...]:
    return extract_results(links, engine_url=engine_url, limit=limit)


def test_results_keep_the_order_and_carry_title_address_and_snippet() -> None:
    hits = _extract(
        PageLink(
            url="https://www.weather.go.kr/w/index.do",
            text="서울 날씨 - 기상청 날씨누리",
            context="서울 날씨 - 기상청 날씨누리 오늘 맑고 낮 최고 3도",
        ),
        PageLink(url="https://news.example.org/a/1", text="내일 한파", context=""),
    )

    assert hits == (
        SearchHit(
            title="서울 날씨 - 기상청 날씨누리",
            url="https://www.weather.go.kr/w/index.do",
            snippet="오늘 맑고 낮 최고 3도",
        ),
        SearchHit(title="내일 한파", url="https://news.example.org/a/1", snippet=""),
    )


def test_wrapped_result_addresses_are_unwrapped() -> None:
    wrapped = "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fpage%3Fa%3D1&rut=abc"

    [hit] = _extract(PageLink(url=wrapped, text="예시 페이지"))

    assert hit.url == "https://example.org/page?a=1"


def test_links_of_the_search_engine_itself_are_not_results() -> None:
    hits = _extract(
        PageLink(url="https://duckduckgo.com/settings", text="설정 바꾸기"),
        PageLink(url="https://html.duckduckgo.com/html/?q=other", text="다른 검색"),
        PageLink(url="https://example.org/", text="예시"),
    )

    assert [hit.url for hit in hits] == ["https://example.org/"]


def test_links_without_text_and_non_web_links_are_skipped() -> None:
    hits = _extract(
        PageLink(url="https://example.org/icon", text=" "),
        PageLink(url="mailto:someone@example.org", text="메일 보내기"),
        PageLink(url="javascript:void(0)", text="더 보기"),
        PageLink(url="https://example.org/real", text="진짜 결과"),
    )

    assert [hit.title for hit in hits] == ["진짜 결과"]


def test_same_address_is_listed_once_and_the_limit_is_kept() -> None:
    links = [
        PageLink(url="https://example.org/a", text="제목 링크"),
        PageLink(url="https://example.org/a#section", text="주소 링크"),
        PageLink(url="https://example.org/b", text="둘째 결과"),
        PageLink(url="https://example.org/c", text="셋째 결과"),
    ]

    hits = _extract(*links, limit=2)

    assert [hit.url for hit in hits] == ["https://example.org/a", "https://example.org/b"]


def test_long_snippet_is_cut() -> None:
    [hit] = _extract(PageLink(url="https://example.org/", text="제목", context="가" * 1000))

    assert len(hit.snippet) == MAX_SNIPPET_CHARACTERS + 1
    assert hit.snippet.endswith("…")


def test_other_sites_under_the_same_country_branch_are_still_results() -> None:
    engine = "https://search.example.co.kr/search?q=test"

    hits = _extract(
        PageLink(url="https://www.example.co.kr/help", text="검색 도움말"),
        PageLink(url="https://news.other.co.kr/1", text="다른 사이트의 글"),
        engine_url=engine,
    )

    assert [hit.url for hit in hits] == ["https://news.other.co.kr/1"]
