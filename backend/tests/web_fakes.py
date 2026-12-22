"""
@file web_fakes.py
@description 웹 도구 테스트에서 쓰는 시험용 브라우저(읽기용, 조작용)입니다. 정해 둔 페이지만 돌려주고 인터넷에 나가지 않습니다.
@module backend.tests.web_fakes
"""

from dataclasses import dataclass, field

from backend.app.ports.web_browser import (
    LoadedPage,
    PageElement,
    PageLink,
    PageView,
    WebBrowserError,
)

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


@dataclass
class FakeSearchWindow:
    """
    정해 둔 검색 결과 페이지를 돌려주는, 사용자가 보는 시험용 Chrome 창.

    @param pages: 주소마다 돌려줄 페이지나 낼 오류
    @param loaded: 검색 탭에서 실제로 연 주소
    @param put_aside_count: 검색을 마치고 창을 비켜 둔 횟수
    @param shown_checks: 사람 확인 화면을 보이려고 창을 편 횟수
    """

    pages: dict[str, LoadedPage | WebBrowserError] = field(default_factory=dict)
    loaded: list[str] = field(default_factory=list)
    put_aside_count: int = 0
    shown_checks: int = 0

    async def load_aside(self, url: str) -> LoadedPage:
        """정해 둔 페이지를 돌려줍니다."""
        self.loaded.append(url)
        page = self.pages.get(url)
        if page is None:
            raise WebBrowserError("시험용 창에 없는 주소입니다.")
        if isinstance(page, WebBrowserError):
            raise page
        return page

    async def put_aside(self) -> None:
        """창을 비켜 두었음을 적어 둡니다."""
        self.put_aside_count += 1

    async def show_check(self) -> None:
        """사람 확인 화면을 보이려고 창을 폈음을 적어 둡니다."""
        self.shown_checks += 1


@dataclass
class FakeOperatedBrowser:
    """
    정해 둔 페이지를 오가는 시험용 조작 브라우저.

    @param pages: 주소마다 보여 줄 페이지나 낼 오류
    @param after: (지금 주소, 요소 번호)마다 누르거나 넣은 뒤에 보여 줄 페이지. 없으면 그대로 있습니다.
    @param swapped: 본 뒤에 페이지가 바꿔 놓은 요소(번호마다)
    @param actions: 실제로 한 조작
    """

    pages: dict[str, PageView | WebBrowserError] = field(default_factory=dict)
    after: dict[tuple[str, int], PageView] = field(default_factory=dict)
    swapped: dict[int, PageElement] = field(default_factory=dict)
    actions: list[tuple[str, ...]] = field(default_factory=list)
    current: PageView | None = None
    is_closed: bool = False
    sign_in_error: WebBrowserError | None = None
    # 누르기에서 낼 오류와, 그때 다시 읽으면 보일 페이지.
    click_error: WebBrowserError | None = None
    after_error: PageView | None = None

    def _shown(self) -> PageView:
        if self.current is None:
            raise WebBrowserError("아직 연 페이지가 없습니다.")
        return self.current

    def _move(self, ref: int) -> PageView:
        shown = self._shown()
        self.current = self.after.get((shown.url, ref), shown)
        return self.current

    async def open(self, url: str) -> PageView:
        """정해 둔 페이지를 엽니다."""
        self.actions.append(("open", url))
        page = self.pages.get(url)
        if page is None:
            raise WebBrowserError("시험용 브라우저에 없는 주소입니다.")
        if isinstance(page, WebBrowserError):
            raise page
        self.current = page
        return page

    async def open_sign_in(self) -> None:
        """로그인 창을 띄운 것을 적습니다. 정해 둔 오류가 있으면 냅니다."""
        if self.sign_in_error is not None:
            raise self.sign_in_error
        self.actions.append(("sign_in",))

    async def look(self) -> PageView:
        """지금 페이지를 돌려줍니다."""
        self.actions.append(("look",))
        return self._shown()

    async def describe(self, ref: int) -> PageElement | None:
        """요소의 지금 모습을 돌려줍니다. 바꿔 놓은 것이 있으면 그것을 돌려줍니다."""
        if ref in self.swapped:
            return self.swapped[ref]
        return next((item for item in self._shown().elements if item.ref == ref), None)

    async def click(self, ref: int) -> PageView:
        """누른 것을 적고, 정해 둔 다음 페이지로 갑니다."""
        self.actions.append(("click", str(ref)))
        if self.click_error is not None:
            if self.after_error is not None:
                self.current = self.after_error
            raise self.click_error
        return self._move(ref)

    async def fill(self, ref: int, text: str, *, submit: bool) -> PageView:
        """넣은 것을 적고, 제출했으면 정해 둔 다음 페이지로 갑니다."""
        self.actions.append(("fill", str(ref), text, "submit" if submit else "stay"))
        return self._move(ref) if submit else self._shown()

    async def aclose(self) -> None:
        """닫았음을 적어 둡니다."""
        self.is_closed = True
