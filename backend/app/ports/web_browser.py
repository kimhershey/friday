"""
@file web_browser.py
@description 인터페이스 — 웹 페이지를 열어 읽는 브라우저의 약속입니다(SVC-BLT-13, 규칙 7).
@module backend.app.ports.web_browser

웹 검색과 페이지 읽기 도구는 이 약속만 봅니다. 실제로는 Playwright로 설치된 Chrome을 띄웁니다.
"""

from dataclasses import dataclass
from typing import Protocol


class WebBrowserError(Exception):
    """페이지를 열지 못했을 때의 오류."""


class WebOfflineError(WebBrowserError):
    """인터넷에 닿지 못했습니다."""


class WebHostNotFoundError(WebBrowserError):
    """사이트의 이름을 찾지 못했습니다. 주소가 틀렸거나 인터넷이 끊긴 경우입니다."""


class WebBlockedError(WebBrowserError):
    """접속을 막은 주소입니다(PC 내부 주소, 사설 대역, http와 https가 아닌 주소)."""


class WebSearchRefusedError(WebBrowserError):
    """검색 엔진이 결과 대신 사람인지 확인하는 화면(CAPTCHA)을 보냈습니다. 결과가 없는 것과 다릅니다."""


class WebSearchCheckShownError(WebBrowserError):
    """검색 엔진이 보낸 사람 확인 화면을 사용자가 보는 창에 띄워 두었습니다. 사용자가 직접 풀어야 합니다."""


class WebBrowserUnavailableError(WebBrowserError):
    """브라우저를 띄우지 못했습니다(Chrome이 설치되어 있지 않은 경우 등)."""


@dataclass(frozen=True)
class PageLink:
    """
    페이지 안의 링크 하나.

    @param url: 링크의 주소(절대 주소)
    @param text: 링크의 글
    @param context: 링크를 둘러싼 묶음의 글. 검색 결과의 요약을 여기서 얻습니다.
    """

    url: str
    text: str
    context: str = ""


@dataclass(frozen=True)
class LoadedPage:
    """
    연 페이지에서 읽은 것.

    @param url: 마지막에 도착한 주소
    @param title: 페이지의 제목
    @param text: 화면에 보이는 본문의 글
    @param links: 페이지 안의 링크
    """

    url: str
    title: str
    text: str
    links: tuple[PageLink, ...] = ()


class WebBrowser(Protocol):
    """
    웹 페이지를 열어 읽는 쪽의 인터페이스.

    구현은 브라우저가 내보내는 모든 요청(넘겨 보내기와 페이지 안의 요청 포함)이
    PC 내부 주소나 사설 대역으로 가지 못하게 막아야 합니다.
    """

    async def load(self, url: str) -> LoadedPage:
        """
        페이지를 열고 본문과 링크를 읽습니다.

        @param url: 열 주소
        @returns: 읽은 페이지
        @raises WebOfflineError: 인터넷에 닿지 못했을 때
        @raises WebHostNotFoundError: 사이트의 이름을 찾지 못했을 때
        @raises WebBlockedError: 막은 주소로 가려 했을 때
        @raises WebBrowserUnavailableError: 브라우저를 띄우지 못했을 때
        @raises WebBrowserError: 그 밖의 까닭으로 열지 못했을 때
        """
        ...

    async def aclose(self) -> None:
        """브라우저를 닫습니다."""
        ...


class SearchWindow(Protocol):
    """
    사용자가 보는 Chrome 창의 따로 둔 탭에서 검색 결과 페이지를 읽는 쪽의 인터페이스.

    창 없이 여는 `WebBrowser`와 달리 검색하는 모습이 사용자에게 보이고, 검색 엔진이 사람 확인 화면을
    보내면 사용자가 그 창에서 직접 풀 수 있습니다. 조작하는 탭(`OperatedBrowser`)은 건드리지 않습니다.
    """

    async def load_aside(self, url: str) -> LoadedPage:
        """
        창의 검색 탭에서 주소를 열고 본문과 링크를 읽습니다. 창을 앞으로 가져오지는 않습니다.

        @param url: 열 주소
        @returns: 읽은 페이지
        @raises WebBrowserUnavailableError: 창을 띄우지 못했을 때(로그인 창이 열려 있는 경우 포함)
        @raises WebBrowserError: 열지 못했을 때(종류는 `WebBrowser.load`와 같습니다)
        """
        ...

    async def put_aside(self) -> None:
        """검색을 마친 창을 비켜 둡니다. 조작하던 탭이 있으면 그 탭을 다시 앞에 보이고, 없으면 창을 내려 둡니다."""
        ...

    async def show_check(self) -> None:
        """사람 확인 화면이 뜬 검색 탭을 사용자가 볼 수 있게, 내려 둔 창을 펴고 그 탭을 앞에 둡니다."""
        ...


@dataclass(frozen=True)
class PageElement:
    """
    조작할 수 있는 페이지의 요소 하나(링크, 단추, 입력 칸).

    @param ref: 이번에 본 페이지 안에서의 번호. 클릭과 입력에서 이 번호로 가리킵니다.
    @param kind: 요소의 종류(link, button, field, select, checkbox)
    @param label: 화면에 보이는 이름(글, 자리 표시, 이름표)
    @param is_password: 비밀번호를 넣는 칸인지
    @param is_search: 검색어를 넣는 칸이거나 검색 양식의 단추인지
    @param is_payment: 카드 번호처럼 결제 정보를 넣는 칸인지
    @param submits: 누르면 양식을 제출하는 단추인지
    @param in_login_form: 비밀번호 칸이 있는 양식 안에 있는지
    @param navigates: 누르면 다른 주소로 옮겨 가기만 하는 링크인지(http나 https 주소를 가진 링크)
    """

    ref: int
    kind: str
    label: str
    is_password: bool = False
    is_search: bool = False
    is_payment: bool = False
    submits: bool = False
    in_login_form: bool = False
    navigates: bool = False


@dataclass(frozen=True)
class PageView:
    """
    조작하는 창에 지금 떠 있는 페이지.

    @param url: 페이지의 주소
    @param title: 페이지의 제목
    @param text: 화면에 보이는 본문의 글
    @param elements: 조작할 수 있는 요소(화면에 나온 순서)
    @param has_payment_form: 결제 정보를 넣는 칸이 있는 페이지인지
    @param playing_media: 페이지의 영상이나 소리가 재생 중인지. 영상이나 소리가 없는 페이지면 None
    """

    url: str
    title: str
    text: str
    elements: tuple[PageElement, ...] = ()
    has_payment_form: bool = False
    playing_media: bool | None = None


class OperatedBrowser(Protocol):
    """
    사용자가 보는 Chrome 창 하나를 조작하는 쪽의 인터페이스(WB-06).

    읽기만 하는 `WebBrowser`와 달리 창과 로그인 상태가 이어집니다. 구현은 모든 접속이
    PC 내부 주소나 사설 대역으로 가지 못하게 막아야 합니다.
    """

    async def open(self, url: str) -> PageView:
        """
        조작하는 창에서 주소를 엽니다.

        @param url: 열 주소
        @returns: 연 페이지
        @raises WebBrowserError: 열지 못했을 때(종류는 `WebBrowser.load`와 같습니다)
        """
        ...

    async def look(self) -> PageView:
        """
        지금 떠 있는 페이지를 다시 읽습니다. 요소의 번호를 새로 매깁니다.

        @raises WebBrowserError: 연 페이지가 없을 때
        """
        ...

    async def describe(self, ref: int) -> PageElement | None:
        """
        번호를 매겨 둔 요소의 지금 모습을 읽습니다. 본 뒤에 페이지가 요소를 바꿨는지 확인하는 데 씁니다.

        @param ref: 요소의 번호
        @returns: 요소의 지금 모습. 페이지에 없으면 None
        """
        ...

    async def click(self, ref: int) -> PageView:
        """
        마지막으로 본 페이지의 요소를 누릅니다.

        @param ref: 요소의 번호
        @returns: 누른 뒤의 페이지
        @raises WebBrowserError: 그런 요소가 없거나 누르지 못했을 때
        """
        ...

    async def fill(self, ref: int, text: str, *, submit: bool) -> PageView:
        """
        마지막으로 본 페이지의 입력 칸에 글을 넣습니다.

        @param ref: 입력 칸의 번호
        @param text: 넣을 글
        @param submit: 넣은 뒤 Enter를 눌러 제출할지
        @returns: 넣은 뒤의 페이지
        @raises WebBrowserError: 그런 칸이 없거나 넣지 못했을 때
        """
        ...

    async def open_sign_in(self) -> None:
        """
        사용자가 사이트에 직접 로그인하도록 같은 프로필로 원격 조작 없는 Chrome 창을 띄웁니다.
        그 창이 열려 있는 동안에는 조작하지 못하고, 닫으면 로그인 상태를 이어 씁니다.

        @raises WebBrowserError: 창을 띄우지 못했을 때
        """
        ...

    async def aclose(self) -> None:
        """조작하는 창을 닫습니다."""
        ...
