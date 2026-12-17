"""
@file test_screen_capture.py
@description 화면을 찍고 화면 요소를 읽어 번호를 붙이는 명령(screen.capture)을 가짜 화면으로 확인합니다(VI-01, VI-02, PRE-09).
@module agent.tests.test_screen_capture
"""

import sys

import pytest

from agent.control.ports import AppWindow, ControlError, WindowShowState
from agent.screen.own_windows import OwnWindows
from agent.screen.ports import RawElement, RawImage, Surface, TextLine, TextReader
from agent.screen.screen_capture import ScreenCapture, clean_name, number_elements
from agent.screen.windows_element_reader import build_element_reader, control_types, kind_of
from agent.screen.windows_screen_grabber import build_screen_grabber
from agent.tests.app_fakes import START_FRAME, FakeDesktop
from agent.tests.screen_fakes import (
    AREA_GRAY,
    PRIMARY_MONITOR,
    SECOND_MONITOR,
    DecodedPng,
    FakeScreen,
)
from shared.protocol.host_control import ControlErrorCode, ScreenRect
from shared.protocol.host_screen import (
    CaptureTarget,
    ElementKind,
    ScreenCaptureArguments,
    ScreenCaptureData,
)

_CHROME = 11
_WORD = 21
_BACKGROUND = (32, 32, 32)
_NO_SHRINK = 4096


def _gray(value: int) -> tuple[int, int, int]:
    return value, value, value


class _Kit:
    """가짜 바탕 화면과 가짜 화면, 그 둘을 쓰는 캡처."""

    def __init__(
        self,
        *,
        with_reader: bool = True,
        image_max_bytes: int | None = None,
        texts: TextReader | None = None,
    ) -> None:
        self.desktop = FakeDesktop()
        self.screen = FakeScreen()
        self.desktop.frames[_WORD] = ScreenRect(left=500, top=300, width=600, height=400)
        self.screen.grays = {_CHROME: 100, _WORD: 150}
        self.sync()
        limits = {} if image_max_bytes is None else {"image_max_bytes": image_max_bytes}
        self.capture = ScreenCapture(
            self.screen,
            self.desktop,
            own=OwnWindows(titles=["FRIDAY"]),
            elements=self.screen if with_reader else None,
            texts=texts,
            **limits,
        )

    def sync(self) -> None:
        """떠 있는 창의 목록을 가짜 화면에 그대로 옮깁니다."""
        self.screen.shown = [
            Surface(window.handle, window.pid, self.desktop.frame(window), window.title)
            for window in self.desktop.open
        ]

    def add_front(self, window: AppWindow, rect: ScreenRect, *, gray: int = 100) -> Surface:
        """맨 앞에 창 하나를 띄웁니다."""
        self.desktop.open.insert(0, window)
        self.desktop.frames[window.handle] = rect
        self.screen.grays[window.handle] = gray
        self.sync()
        return self.screen.shown[0]

    def add_popup(self, handle: int, pid: int, rect: ScreenRect, *, gray: int) -> Surface:
        """제목 없는 팝업(메뉴)을 맨 앞에 띄웁니다. 프로그램의 창 목록에는 없습니다."""
        popup = Surface(handle=handle, pid=pid, rect=rect)
        self.screen.shown.insert(0, popup)
        self.screen.grays[handle] = gray
        return popup

    async def shoot(self, **arguments: object) -> tuple[ScreenCaptureData, DecodedPng]:
        values = {"max_long_side": _NO_SHRINK, **arguments}
        data = await self.capture.capture(ScreenCaptureArguments.model_validate(values))
        return data, DecodedPng(data.image)


class _Texts:
    """가짜 글자 인식. 읽을 줄을 정해 두고, 받은 그림의 크기를 적어 둡니다."""

    def __init__(self, *lines: TextLine, fails: bool = False) -> None:
        self.lines = list(lines)
        self.fails = fails
        self.sizes: list[tuple[int, int]] = []

    def read(self, image: RawImage) -> list[TextLine]:
        self.sizes.append((image.width, image.height))
        if self.fails:
            raise OSError("읽지 못함")
        return list(self.lines)


def _line(text: str, left: int, top: int) -> TextLine:
    return TextLine(text=text, rect=ScreenRect(left=left, top=top, width=60, height=20))


def _button(name: str, left: int, top: int, **extra: object) -> RawElement:
    rect = ScreenRect(left=left, top=top, width=80, height=30)
    return RawElement(kind=ElementKind.BUTTON, name=name, rect=rect, **extra)  # type: ignore[arg-type]


# ── 무엇을 찍는지 ─────────────────────────────────────────


async def test_the_window_in_use_is_taken_alone() -> None:
    kit = _Kit()

    data, picture = await kit.shoot()

    assert data.rect == START_FRAME
    assert (data.app_name, data.window_title) == ("chrome.exe", "뉴스 - Chrome")
    assert (picture.width, picture.height) == (800, 600)
    assert picture.rgb(0, 0) == _gray(100)
    # 뒤에 있는 다른 프로그램의 창은 겹쳐 있어도 들어가지 않습니다.
    assert picture.rgb(799, 599) == _gray(100)
    assert kit.screen.window_grabs == [_CHROME]
    assert data.without_own_windows is True


async def test_fridays_own_window_in_front_is_passed_over() -> None:
    kit = _Kit()
    kit.add_front(
        AppWindow(1, 900, "msedge.exe", "FRIDAY - Microsoft Edge", is_foreground=True), START_FRAME
    )

    data, _picture = await kit.shoot()

    assert data.window_title == "뉴스 - Chrome"
    assert kit.screen.window_grabs == [_CHROME]


async def test_a_window_put_down_is_passed_over() -> None:
    kit = _Kit()
    kit.desktop.states[_CHROME] = WindowShowState.MINIMIZED
    kit.desktop.states[12] = WindowShowState.MINIMIZED

    data, _picture = await kit.shoot()

    assert data.window_title == "보고서.docx - Word"
    assert data.rect == ScreenRect(left=500, top=300, width=600, height=400)


async def test_a_menu_the_window_opened_is_laid_over_it() -> None:
    kit = _Kit()
    # 창의 오른쪽 아래로 삐져나온 메뉴.
    kit.add_popup(900, 100, ScreenRect(left=850, top=650, width=200, height=100), gray=220)

    data, picture = await kit.shoot()

    assert data.rect == ScreenRect(left=100, top=100, width=950, height=650)
    assert picture.rgb(10, 10) == _gray(100)
    assert picture.rgb(760, 560) == _gray(220)
    assert picture.rgb(940, 640) == _gray(220)
    # 창도 메뉴도 없는 자리는 바탕으로 채웁니다.
    assert picture.rgb(940, 10) == _BACKGROUND
    assert kit.screen.window_grabs == [_CHROME, 900]


async def test_a_dialog_owned_by_the_window_is_laid_over_even_from_another_process() -> None:
    kit = _Kit()
    dialog = Surface(
        handle=901,
        pid=555,
        rect=ScreenRect(left=200, top=200, width=100, height=100),
        owner=_CHROME,
    )
    kit.screen.shown.insert(0, dialog)
    kit.screen.grays[901] = 180

    _data, picture = await kit.shoot()

    assert picture.rgb(150, 150) == _gray(180)


async def test_fridays_overlay_is_left_out_of_the_picture() -> None:
    kit = _Kit()
    # 같은 브라우저로 띄운 프라이데이의 창이 쓰던 창을 덮고 있습니다.
    kit.add_front(
        AppWindow(2, 100, "chrome.exe", "FRIDAY", is_foreground=True), START_FRAME, gray=5
    )

    data, picture = await kit.shoot()

    assert picture.rgb(400, 300) == _gray(100)
    assert data.without_own_windows is True
    assert 2 not in kit.screen.window_grabs


async def test_another_programs_popup_in_front_is_left_out() -> None:
    kit = _Kit()
    # 다른 프로그램이 띄운 알림이 쓰던 창의 한쪽을 덮고 있습니다.
    kit.add_popup(950, 300, ScreenRect(left=600, top=400, width=300, height=200), gray=240)

    data, picture = await kit.shoot()

    assert data.rect == START_FRAME
    assert picture.rgb(600, 400) == _gray(100)
    assert kit.screen.window_grabs == [_CHROME]


async def test_a_window_that_cannot_be_taken_alone_is_taken_as_shown() -> None:
    kit = _Kit()
    kit.screen.unprintable.add(_CHROME)

    data, picture = await kit.shoot()

    assert picture.rgb(5, 5) == _gray(AREA_GRAY)
    assert kit.screen.area_grabs == [START_FRAME]
    assert data.without_own_windows is False


async def test_the_screen_is_taken_as_shown_when_nothing_is_to_be_left_out() -> None:
    kit = _Kit()

    data, picture = await kit.shoot(skip_own_windows=False)

    assert picture.rgb(5, 5) == _gray(AREA_GRAY)
    assert kit.screen.area_grabs == [START_FRAME]
    assert kit.screen.window_grabs == []
    assert data.without_own_windows is False


async def test_the_whole_monitor_holds_every_window_but_fridays() -> None:
    kit = _Kit()
    kit.add_front(
        AppWindow(2, 900, "msedge.exe", "FRIDAY", is_foreground=True), PRIMARY_MONITOR, gray=5
    )
    # 두 번째 모니터에만 있는 창은 들어가지 않습니다.
    kit.desktop.frames[31] = ScreenRect(left=2000, top=100, width=400, height=300)
    kit.sync()

    data, picture = await kit.shoot(target="screen")

    assert data.rect == PRIMARY_MONITOR
    assert (picture.width, picture.height) == (1920, 1080)
    assert picture.rgb(150, 150) == _gray(100)
    # 워드는 크롬 뒤에 있어, 크롬과 겹치지 않는 자리에서만 보입니다.
    assert picture.rgb(1000, 650) == _gray(150)
    assert picture.rgb(1800, 1000) == _BACKGROUND
    assert 2 not in kit.screen.window_grabs
    assert 31 not in kit.screen.window_grabs


async def test_the_monitor_of_the_window_in_use_is_taken() -> None:
    kit = _Kit()
    kit.desktop.frames[_CHROME] = ScreenRect(left=2100, top=200, width=1000, height=800)
    kit.sync()

    data, _picture = await kit.shoot(target=CaptureTarget.SCREEN, max_long_side=1280)

    assert data.rect == SECOND_MONITOR
    assert (data.image_width, data.image_height) == (1280, 720)


async def test_no_window_at_all() -> None:
    kit = _Kit()
    kit.desktop.open = []
    kit.sync()

    with pytest.raises(ControlError) as caught:
        await kit.shoot()
    assert caught.value.code is ControlErrorCode.FAILED
    assert "찍을 창이 없습니다" in caught.value.detail

    data, picture = await kit.shoot(target="screen")
    assert data.rect == PRIMARY_MONITOR
    assert (data.app_name, data.window_title) == (None, None)
    assert picture.rgb(0, 0) == _BACKGROUND


async def test_a_failure_of_the_system_is_reported() -> None:
    kit = _Kit()
    kit.screen.failure = OSError(5, "액세스가 거부되었습니다")

    with pytest.raises(ControlError) as caught:
        await kit.shoot()

    assert caught.value.code is ControlErrorCode.FAILED
    assert "액세스가 거부되었습니다" in caught.value.detail


# ── 그림의 크기 ───────────────────────────────────────────


async def test_the_picture_is_shrunk_to_the_asked_long_side() -> None:
    kit = _Kit()

    data, picture = await kit.shoot(max_long_side=400)

    assert (data.image_width, data.image_height) == (400, 300)
    assert (picture.width, picture.height) == (400, 300)
    # 그림을 줄여도 화면 위의 자리는 그대로입니다.
    assert data.rect == START_FRAME


async def test_a_picture_over_the_size_limit_is_shrunk_further() -> None:
    kit = _Kit(image_max_bytes=64)

    data, _picture = await kit.shoot(max_long_side=1280)

    # 더 줄일 수 없는 데까지 줄여서 보냅니다.
    assert (data.image_width, data.image_height) == (256, 192)


# ── 화면 요소 ─────────────────────────────────────────────


async def test_elements_are_numbered_from_the_front_window() -> None:
    kit = _Kit()
    menu = kit.add_popup(900, 100, ScreenRect(left=120, top=140, width=200, height=200), gray=220)
    kit.screen.elements[_CHROME] = [
        _button("뒤로", 110, 105),
        # 메뉴에 가린 단추.
        _button("가려진 단추", 150, 200),
        RawElement(ElementKind.INPUT, "", ScreenRect(left=300, top=105, width=400, height=30)),
        _button("내려받기", 700, 650, is_enabled=False),
    ]
    kit.screen.elements[menu.handle] = [
        RawElement(
            ElementKind.MENU_ITEM, "새 탭", ScreenRect(left=120, top=140, width=200, height=30)
        ),
        RawElement(
            ElementKind.MENU_ITEM, "설정", ScreenRect(left=120, top=170, width=200, height=30)
        ),
    ]

    data, _picture = await kit.shoot(with_elements=True)

    listed = [(item.number, item.kind, item.name, item.is_enabled) for item in data.elements]
    assert listed == [
        (1, ElementKind.MENU_ITEM, "새 탭", True),
        (2, ElementKind.MENU_ITEM, "설정", True),
        (3, ElementKind.BUTTON, "뒤로", True),
        (4, ElementKind.INPUT, "", True),
        (5, ElementKind.BUTTON, "내려받기", False),
    ]
    assert data.elements[2].rect == ScreenRect(left=110, top=105, width=80, height=30)
    assert data.elements_cut is False
    # 달라는 수의 세 배를 읽어 고릅니다.
    assert kit.screen.element_reads == [(900, 180), (_CHROME, 180)]


async def test_elements_are_not_read_unless_asked() -> None:
    kit = _Kit()
    kit.screen.elements[_CHROME] = [_button("뒤로", 110, 105)]

    data, _picture = await kit.shoot()

    assert data.elements == []
    assert kit.screen.element_reads == []


async def test_more_elements_than_asked_are_cut() -> None:
    kit = _Kit()
    kit.screen.elements[_CHROME] = [
        _button(f"단추 {index}", 110, 105 + index * 40) for index in range(5)
    ]

    data, _picture = await kit.shoot(with_elements=True, max_elements=3)

    assert [item.name for item in data.elements] == ["단추 0", "단추 1", "단추 2"]
    assert data.elements_cut is True


async def test_the_picture_still_comes_when_elements_cannot_be_read() -> None:
    kit = _Kit()
    kit.screen.unreadable.add(_CHROME)

    data, picture = await kit.shoot(with_elements=True)

    assert data.elements == []
    assert picture.width == 800


async def test_a_system_without_an_element_reader_gives_the_picture_only() -> None:
    kit = _Kit(with_reader=False)

    data, _picture = await kit.shoot(with_elements=True)

    assert data.elements == []


def test_elements_out_of_sight_or_without_use_are_dropped() -> None:
    area = ScreenRect(left=0, top=0, width=500, height=500)
    surface = Surface(handle=1, pid=1, rect=area)
    found = [
        _button("보임", 10, 10),
        _button("스크롤 밖", 10, 50, is_offscreen=True),
        _button("그림 밖", 900, 900),
        RawElement(
            ElementKind.BUTTON, "크기 없음", ScreenRect(left=10, top=90, width=0, height=30)
        ),
        _button("", 10, 130),
        _button("  두 번\n읽힘  ", 10, 170),
        _button("두 번 읽힘", 10, 170),
        RawElement(ElementKind.COMBO_BOX, "", ScreenRect(left=10, top=210, width=80, height=30)),
    ]

    chosen, is_cut = number_elements([(surface, found)], area, limit=10)

    assert [(item.number, item.name) for item in chosen] == [
        (1, "보임"),
        (2, "두 번 읽힘"),
        (3, ""),
    ]
    assert is_cut is False


def test_a_long_name_is_tidied_and_cut() -> None:
    assert clean_name("  저장\t하고\n닫기 ") == "저장 하고 닫기"
    assert len(clean_name("가" * 200)) == 60


# ── 프라이데이의 창을 가리는 규칙 ─────────────────────────


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("FRIDAY", True),
        ("  friday ", True),
        ("FRIDAY - Google Chrome", True),
        ("FRIDAY — Microsoft Edge", True),
        ("FRIDAY 계획.docx - Word", False),
        ("Black Friday 세일 - Chrome", False),
        ("", False),
    ],
)
def test_fridays_windows_are_told_by_their_title(title: str, expected: bool) -> None:
    own = OwnWindows(titles=["FRIDAY", "  "])

    assert own.is_own(100, title) is expected


def test_fridays_windows_are_told_by_their_process() -> None:
    own = OwnWindows(titles=[], pids=[4242])

    assert own.is_own(4242, "아무 제목") is True
    assert own.is_own(100, "FRIDAY") is False


# ── Windows 쪽의 순수한 부분 ──────────────────────────────


def test_control_types_are_read_as_element_kinds() -> None:
    assert kind_of(50000) is ElementKind.BUTTON
    assert kind_of(50004) is ElementKind.INPUT
    assert kind_of(50011) is ElementKind.MENU_ITEM
    assert kind_of(50019) is ElementKind.TAB
    # 창, 틀, 글 같은 종류는 읽지 않습니다.
    assert kind_of(50032) is None
    assert kind_of(50020) is None
    assert control_types() == tuple(sorted(control_types()))
    assert all(kind_of(control_type) is not None for control_type in control_types())


@pytest.mark.skipif(sys.platform == "win32", reason="Windows에서는 실제 구현을 내줍니다.")
def test_other_systems_do_not_take_the_command() -> None:
    assert build_screen_grabber() is None
    assert build_element_reader() is None


# ── 그림에서 읽은 글자 ────────────────────────────────────


async def test_a_window_with_few_elements_gets_the_text_read_from_the_picture() -> None:
    # 창의 자리는 (100, 100)부터입니다. 글자 줄의 자리는 그림 안의 자리이므로 화면의 자리로 옮깁니다.
    texts = _Texts(_line("뒤로", 10, 5), _line("친구", 30, 70), _line("", 30, 120))
    kit = _Kit(texts=texts)
    kit.screen.elements[_CHROME] = [_button("뒤로", 110, 105)]

    data, _picture = await kit.shoot(with_elements=True)

    listed = [(item.number, item.kind, item.name) for item in data.elements]
    # 같은 자리에 같은 이름의 단추가 있는 "뒤로"와 빈 줄은 넣지 않습니다.
    assert listed == [(1, ElementKind.BUTTON, "뒤로"), (2, ElementKind.TEXT, "친구")]
    assert data.elements[1].rect == ScreenRect(left=130, top=170, width=60, height=20)
    # 줄이기 전의 그림을 읽습니다.
    assert texts.sizes == [(800, 600)]


async def test_a_window_with_enough_elements_is_not_read_for_text() -> None:
    texts = _Texts(_line("친구", 30, 70))
    kit = _Kit(texts=texts)
    kit.screen.elements[_CHROME] = [_button(f"단추 {n}", 110, 105 + n * 35) for n in range(12)]

    data, _picture = await kit.shoot(with_elements=True)

    assert len(data.elements) == 12
    assert texts.sizes == []


async def test_text_is_not_read_unless_elements_are_asked() -> None:
    texts = _Texts(_line("친구", 30, 70))
    kit = _Kit(texts=texts)

    data, _picture = await kit.shoot()

    assert data.elements == []
    assert texts.sizes == []


async def test_the_elements_still_come_when_text_cannot_be_read() -> None:
    kit = _Kit(texts=_Texts(_line("친구", 30, 70), fails=True))
    kit.screen.elements[_CHROME] = [_button("뒤로", 110, 105)]

    data, _picture = await kit.shoot(with_elements=True)

    assert [item.name for item in data.elements] == ["뒤로"]
    assert data.elements_cut is False


async def test_text_beyond_the_asked_number_is_cut() -> None:
    texts = _Texts(_line("친구", 30, 70), _line("채팅", 30, 120), _line("더보기", 30, 170))
    kit = _Kit(texts=texts)
    kit.screen.elements[_CHROME] = [_button("뒤로", 110, 105)]

    data, _picture = await kit.shoot(with_elements=True, max_elements=2)

    assert [item.name for item in data.elements] == ["뒤로", "친구"]
    assert data.elements_cut is True
