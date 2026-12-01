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
