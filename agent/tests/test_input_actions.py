"""
@file test_input_actions.py
@description 화면 조작의 입력 동작(HST-CTL-07, PC-06)의 테스트 — 동작을 기본 입력으로 나누고, 해서는 안 되는 자리와 창을 막습니다.
@module agent.tests.test_input_actions
"""

import pytest

from agent.control.input_actions import InputActions
from agent.control.input_exit import ACTOR_TEXT_ENTRY, InputExit
from agent.control.ports import AppWindow, ControlError
from agent.screen.own_windows import OwnWindows
from agent.screen.ports import Surface
from agent.tests.app_fakes import FakeDesktop
from agent.tests.input_fakes import FakeInputDevice
from agent.tests.screen_fakes import FakeScreen
from agent.tests.text_fakes import FakeTextDevice
from shared.protocol.host_control import ControlErrorCode, ScreenRect
from shared.protocol.host_input import (
    InputActArguments,
    InputActData,
    InputActionKind,
    ScreenPoint,
)

_NOTEPAD = ScreenRect(left=100, top=100, width=800, height=600)
_FRIDAY = ScreenRect(left=600, top=400, width=400, height=300)
_INSIDE = ScreenPoint(x=200, y=200)


class _Kit:
    """가짜 화면, 가짜 창, 가짜 입력 장치로 꾸린 입력 동작."""

    def __init__(self) -> None:
        self.device = FakeInputDevice()
        self.typist = FakeTextDevice()
        self.desktop = FakeDesktop()
        self.screen = FakeScreen()
        self.pauses: list[float] = []
        self.exit = InputExit(device=self.device, typist=self.typist)
        # 메모장이 맨 앞에 있고, 지금 쓰는 창입니다.
        self.desktop.open = [
            AppWindow(31, 300, "Notepad.exe", "제목 없음 - 메모장", is_foreground=True),
            AppWindow(11, 100, "chrome.exe", "뉴스 - Chrome"),
        ]
        self.desktop.frames[31] = _NOTEPAD
        self.screen.shown = [Surface(handle=31, pid=300, rect=_NOTEPAD, title="제목 없음 - 메모장")]
        self.actions = InputActions(
            self.exit,
            grabber=self.screen,
            apps=self.desktop,
            own=OwnWindows(titles=("FRIDAY",)),
            pause=self.pauses.append,
        )

    async def pointer(
        self, kind: InputActionKind, *, point: ScreenPoint = _INSIDE, notches: int = 0
    ) -> InputActData:
        """다루기로 한 창(메모장) 안에서 마우스 동작 하나를 시킵니다."""
        arguments = InputActArguments(kind=kind, point=point, bounds=_NOTEPAD, notches=notches)
        return await self.actions.act(arguments)

    def put_friday_in_front(self) -> None:
        """프라이데이의 창을 메모장의 오른쪽 아래에 겹쳐 띄웁니다."""
        friday = Surface(handle=91, pid=900, rect=_FRIDAY, title="FRIDAY")
        self.screen.shown.insert(0, friday)


async def test_click_moves_then_presses_and_releases() -> None:
    kit = _Kit()

    data = await kit.pointer(InputActionKind.CLICK)

    assert kit.device.events == [("move", 200, 200), ("press", "left"), ("release", "left")]
    assert data.app_name == "Notepad.exe"
    assert data.window_title == "제목 없음 - 메모장"
    assert data.rect == _NOTEPAD
    # 옮긴 뒤와 누른 뒤에 프로그램이 알아차릴 틈을 둡니다.
    assert len(kit.pauses) == 2
    assert kit.exit.holder is None


async def test_double_click_presses_twice() -> None:
    kit = _Kit()

    await kit.pointer(InputActionKind.DOUBLE_CLICK)

    assert kit.device.events == [
        ("move", 200, 200),
        ("press", "left"),
        ("release", "left"),
        ("press", "left"),
        ("release", "left"),
    ]


async def test_right_click_uses_the_right_button() -> None:
    kit = _Kit()

    await kit.pointer(InputActionKind.RIGHT_CLICK)

    assert kit.device.events == [("move", 200, 200), ("press", "right"), ("release", "right")]


async def test_hover_only_moves() -> None:
    kit = _Kit()

    await kit.pointer(InputActionKind.HOVER)

    assert kit.device.events == [("move", 200, 200)]


async def test_scroll_moves_then_turns_the_wheel() -> None:
    kit = _Kit()

    await kit.pointer(InputActionKind.SCROLL, notches=-5)

    assert kit.device.events == [("move", 200, 200), ("wheel", -5)]


async def test_point_outside_the_approved_window_is_refused() -> None:
    """승인받은 창을 찍은 자리의 밖은 누르지 않습니다."""
    kit = _Kit()

    with pytest.raises(ControlError) as caught:
        await kit.pointer(InputActionKind.CLICK, point=ScreenPoint(x=50, y=50))

    assert caught.value.code is ControlErrorCode.FAILED
    assert "밖" in caught.value.detail
    assert kit.device.events == []


async def test_point_with_no_window_is_refused() -> None:
    """찍은 뒤에 창이 닫혔으면 누르지 않고 화면을 다시 보게 합니다."""
    kit = _Kit()
    kit.screen.shown = []

    with pytest.raises(ControlError, match="창이 없습니다"):
        await kit.pointer(InputActionKind.CLICK)

    assert kit.device.events == []


async def test_point_on_fridays_own_window_is_refused() -> None:
    """그 자리의 맨 위가 프라이데이의 창이면 누르지 않습니다(승인 단추를 스스로 누르는 길을 막음)."""
    kit = _Kit()
    kit.put_friday_in_front()

    with pytest.raises(ControlError, match="프라이데이의 창"):
        await kit.pointer(InputActionKind.CLICK, point=ScreenPoint(x=700, y=500))

    assert kit.device.events == []


async def test_fridays_click_through_veil_does_not_block_the_window_under_it() -> None:
    """프라이데이가 일하는 동안 모니터를 덮는 막은 클릭을 넘기므로, 그 아래의 창을 누릅니다."""
    kit = _Kit()
    veil = Surface(
        handle=92,
        pid=900,
        rect=ScreenRect(left=0, top=0, width=1920, height=1080),
        title="FRIDAY",
        passes_clicks=True,
    )
    kit.screen.shown.insert(0, veil)

    data = await kit.pointer(InputActionKind.CLICK)

    assert kit.device.events[0] == ("move", 200, 200)
    assert data.window_title == "제목 없음 - 메모장"


async def test_point_beside_fridays_window_is_allowed() -> None:
    kit = _Kit()
    kit.put_friday_in_front()

    await kit.pointer(InputActionKind.CLICK)

    assert kit.device.events[0] == ("move", 200, 200)


async def test_terminal_window_is_refused() -> None:
    """터미널에서는 키 입력이 곧 명령 실행이라 다루지 않습니다."""
    kit = _Kit()
    kit.desktop.open = [AppWindow(31, 300, "WindowsTerminal.exe", "PowerShell", is_foreground=True)]

    with pytest.raises(ControlError, match="터미널"):
        await kit.pointer(InputActionKind.CLICK)
    with pytest.raises(ControlError, match="터미널"):
        await kit.actions.act(InputActArguments(kind=InputActionKind.KEYS, keys=["enter"]))
    with pytest.raises(ControlError, match="터미널"):
        await kit.actions.act(InputActArguments(kind=InputActionKind.TYPE, text="dir"))

    assert kit.device.events == []
    assert kit.typist.typed == []


async def test_popup_of_the_same_program_is_known_by_its_process() -> None:
    """메뉴와 팝업은 제목이 없어도 같은 프로세스의 창으로 알아봅니다."""
    kit = _Kit()
    menu = Surface(handle=77, pid=300, rect=ScreenRect(left=150, top=150, width=200, height=300))
    kit.screen.shown.insert(0, menu)

    data = await kit.pointer(InputActionKind.CLICK)

    assert data.app_name == "Notepad.exe"
    assert data.rect == menu.rect


async def test_key_combination_holds_the_modifiers_around_the_key() -> None:
    kit = _Kit()

    data = await kit.actions.act(
        InputActArguments(kind=InputActionKind.KEYS, keys=["ctrl", "shift", "s"])
    )

    assert kit.device.events == [
        ("key_down", "ctrl"),
        ("key_down", "shift"),
        ("key_down", "s"),
        ("key_up", "s"),
        ("key_up", "shift"),
        ("key_up", "ctrl"),
    ]
    assert data.app_name == "Notepad.exe"
    assert data.rect == _NOTEPAD


async def test_single_key_is_pressed_and_released() -> None:
    kit = _Kit()

    await kit.actions.act(InputActArguments(kind=InputActionKind.KEYS, keys=["enter"]))

    assert kit.device.events == [("key_down", "enter"), ("key_up", "enter")]


async def test_keys_are_refused_when_fridays_window_would_receive_them() -> None:
    kit = _Kit()
    kit.desktop.open = [AppWindow(91, 900, "friday.exe", "FRIDAY", is_foreground=True)]

    with pytest.raises(ControlError, match="프라이데이의 창"):
        await kit.actions.act(InputActArguments(kind=InputActionKind.KEYS, keys=["enter"]))

    assert kit.device.events == []


async def test_keys_are_refused_when_no_window_is_in_use() -> None:
    kit = _Kit()
    kit.desktop.open = [AppWindow(11, 100, "chrome.exe", "뉴스 - Chrome")]

    with pytest.raises(ControlError, match="입력을 받을 창이 없습니다"):
        await kit.actions.act(InputActArguments(kind=InputActionKind.TYPE, text="글"))


async def test_typing_cleans_the_text_and_goes_through_the_exit() -> None:
    kit = _Kit()

    await kit.actions.act(
        InputActArguments(kind=InputActionKind.TYPE, text="첫 줄\r\n둘째\t줄\x07")
    )

    assert kit.typist.typed == ["첫 줄\n둘째 줄"]
    assert kit.device.events == []


async def test_typing_nothing_but_control_characters_is_refused() -> None:
    kit = _Kit()

    with pytest.raises(ControlError, match="적을 글자가 없습니다"):
        await kit.actions.act(InputActArguments(kind=InputActionKind.TYPE, text="\x07\x08"))

    assert kit.exit.holder is None


async def test_action_is_refused_while_another_actor_is_typing() -> None:
    """받아 적기가 나가는 동안에는 화면 조작의 입력을 내지 않습니다(PRE-03)."""
    kit = _Kit()

    with (
        kit.exit.hold(ACTOR_TEXT_ENTRY),
        pytest.raises(ControlError, match="다른 입력이 나가는 중"),
    ):
        await kit.pointer(InputActionKind.CLICK)

    assert kit.device.events == []


async def test_os_refusal_is_reported_and_the_button_is_not_left_down() -> None:
    """운영체제가 놓는 입력을 막아도, 출구가 나오면서 다시 놓아 봅니다."""
    kit = _Kit()
    kit.device.failures["release"] = PermissionError(13, "권한이 더 높은 창")

    with pytest.raises(ControlError, match="권한이 더 높은 창"):
        await kit.pointer(InputActionKind.CLICK)

    assert kit.device.events == [("move", 200, 200), ("press", "left")]
    assert kit.exit.buttons_down == set()
    assert kit.exit.holder is None


def test_arguments_must_fit_the_kind() -> None:
    """규약이 동작의 종류에 맞지 않는 값을 받지 않습니다."""
    with pytest.raises(ValueError, match="자리"):
        InputActArguments(kind=InputActionKind.CLICK)
    with pytest.raises(ValueError, match="굴릴 칸"):
        InputActArguments(kind=InputActionKind.SCROLL, point=_INSIDE, bounds=_NOTEPAD)
    with pytest.raises(ValueError, match="누를 키"):
        InputActArguments(kind=InputActionKind.KEYS)
    with pytest.raises(ValueError, match="누를 수 없는 키"):
        InputActArguments(kind=InputActionKind.KEYS, keys=["win"])
    with pytest.raises(ValueError, match="함께 누르는 키만"):
        InputActArguments(kind=InputActionKind.KEYS, keys=["s", "ctrl"])
    with pytest.raises(ValueError, match="함께 누르는 키만으로는"):
        InputActArguments(kind=InputActionKind.KEYS, keys=["ctrl", "shift"])
    with pytest.raises(ValueError, match="두 번"):
        InputActArguments(kind=InputActionKind.KEYS, keys=["ctrl", "ctrl", "s"])
    with pytest.raises(ValueError, match="적을 글"):
        InputActArguments(kind=InputActionKind.TYPE)
