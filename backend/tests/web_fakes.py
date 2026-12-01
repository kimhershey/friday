"""
@file web_fakes.py
@description 웹 도구 테스트에서 쓰는 시험용 브라우저입니다. 정해 둔 페이지만 돌려주고 인터넷에 나가지 않습니다.
@module backend.tests.web_fakes
"""

from dataclasses import dataclass, field

from backend.app.ports.web_browser import LoadedPage, PageLink, WebBrowserError

SEARCH_URL_PREFIX = "https://html.duckduckgo.com/html/?q="


def result_page(url: str, *hits: tuple[str, str, str]) -> LoadedPage:
    """
    검색 결과 페이지를 만듭니다.

    @param url: 결과 페이지의 주소
    @param hits: 결과마다 (제목, 주소, 요약)
    """
    links = tuple(
        PageLink(url=hit_url, text=title, context=f"{title} {snippet}")
        for title, hit_url, snippet in hits
    )
    return LoadedPage(url=url, title="검색 결과", text="", links=links)


@dataclass
class FakeWebBrowser:
    """
    정해 둔 페이지를 돌려주는 시험용 브라우저.

    @param pages: 주소마다 돌려줄 페이지나 낼 오류
    @param loaded: 실제로 연 주소
    """

    pages: dict[str, LoadedPage | WebBrowserError] = field(default_factory=dict)
    loaded: list[str] = field(default_factory=list)
    is_closed: bool = False

    async def load(self, url: str) -> LoadedPage:
        """정해 둔 페이지를 돌려줍니다."""
        self.loaded.append(url)
        page = self.pages.get(url)
        if page is None:
            raise WebBrowserError("시험용 브라우저에 없는 주소입니다.")
        if isinstance(page, WebBrowserError):
            raise page
        return page

    async def aclose(self) -> None:
        """닫았음을 적어 둡니다."""
        self.is_closed = True
