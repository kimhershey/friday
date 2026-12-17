"""
@file ports.py
@description 화면(HST-SCR) — 화면을 찍고 화면 요소를 읽는 일을 운영체제에서 하는 쪽의 약속입니다.
@module agent.screen.ports

모든 동작은 잠깐 막힐 수 있어, 부르는 쪽이 다른 스레드에서 부릅니다.
자리는 모든 모니터를 잇는 하나의 좌표계(실제 화소)로 주고받습니다.
"""

from dataclasses import dataclass
from typing import Protocol

from shared.protocol.host_control import ScreenRect
from shared.protocol.host_screen import ElementKind

BYTES_PER_PIXEL = 4


@dataclass(frozen=True)
class RawImage:
    """
    줄이거나 묶기 전의 그림.

    @param width: 너비(화소)
    @param height: 높이(화소)
    @param bgra: 위에서 아래로, 화소마다 파랑·초록·빨강·투명도 순서의 바이트
    """

    width: int
    height: int
    bgra: bytes

    def __post_init__(self) -> None:
        if self.width < 1 or self.height < 1:
            raise ValueError("그림의 너비와 높이는 1 이상이어야 합니다")
        if len(self.bgra) != self.width * self.height * BYTES_PER_PIXEL:
            raise ValueError("그림의 바이트 수가 너비와 높이에 맞지 않습니다")


@dataclass(frozen=True)
class Surface:
    """
    화면에 보이는 최상위 창 하나. 제목이 없는 메뉴와 팝업, 작업 표시줄도 들어갑니다.

    @param handle: 창의 식별 값
    @param pid: 창을 가진 프로세스의 번호
    @param rect: 눈에 보이는 자리
    @param title: 창의 제목. 없으면 빈 글
    @param owner: 이 창을 띄운 창의 식별 값. 없으면 None
    @param passes_clicks: 클릭을 아래 창으로 넘기는 창인지(WS_EX_TRANSPARENT). 프라이데이의 막처럼 화면을 덮어도
        클릭은 받지 않는 창입니다.
    """

    handle: int
    pid: int
    rect: ScreenRect
    title: str = ""
    owner: int | None = None
    passes_clicks: bool = False


class ScreenGrabber(Protocol):
    """화면을 찍는 쪽의 약속(HST-SCR-01)."""

    def surfaces(self) -> list[Surface]:
        """화면에 보이는 최상위 창을 앞에 있는 것부터 내줍니다. 최소화된 창은 뺍니다."""
        ...

    def monitors(self) -> list[ScreenRect]:
        """모니터마다 화면 전체의 자리를 내줍니다. 주 모니터가 먼저입니다."""
        ...

    def grab_window(self, surface: Surface) -> RawImage | None:
        """
        창 하나만 찍습니다. 다른 창에 가려 있어도 그 창의 그림만 나옵니다.

        @returns: `surface.rect`와 크기가 같은 그림. 운영체제가 그 창을 찍어 주지 않으면 None
        """
        ...

    def grab_area(self, rect: ScreenRect) -> RawImage:
        """
        화면의 한 자리를 모니터에 보이는 그대로 찍습니다. 그 위에 뜬 창이 모두 들어갑니다.

        @raises OSError: 운영체제가 찍어 주지 않을 때
        """
        ...


@dataclass(frozen=True)
class RawElement:
    """
    운영체제에서 읽은 화면 요소 하나.

    @param kind: 종류
    @param name: 이름. 없으면 빈 글
    @param rect: 화면 위의 자리
    @param is_enabled: 누르거나 적을 수 있는지
    @param is_offscreen: 스크롤 밖이라 지금은 보이지 않는지
    """

    kind: ElementKind
    name: str
    rect: ScreenRect
    is_enabled: bool = True
    is_offscreen: bool = False


@dataclass(frozen=True)
class TextLine:
    """
    그림에서 읽은 글자 한 줄.

    @param text: 읽은 글자
    @param rect: 그림 안의 자리(그림의 왼쪽 위가 0, 0)
    """

    text: str
    rect: ScreenRect


class TextReader(Protocol):
    """그림에서 글자 줄을 읽는 쪽의 약속. 화면 요소를 거의 내놓지 않는 창을 돕습니다."""

    def read(self, image: RawImage) -> list[TextLine]:
        """
        그림에서 글자 줄과 그 자리를 읽습니다.

        @param image: 읽을 그림(줄이기 전)
        @raises OSError: 읽지 못했을 때
        """
        ...


class ElementReader(Protocol):
    """창 안의 화면 요소를 읽는 쪽의 약속(HST-SCR-02)."""

    def read(self, surface: Surface, limit: int) -> list[RawElement]:
        """
        창 안의 단추, 메뉴, 입력 칸 같은 요소를 읽습니다. 입력 칸에 적힌 값은 읽지 않습니다.

        @param surface: 읽을 창
        @param limit: 읽을 요소의 최대 수
        @raises OSError: 운영체제가 읽어 주지 않을 때
        """
        ...
