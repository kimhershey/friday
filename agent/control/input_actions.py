"""
@file input_actions.py
@description PC 제어와 조회(HST-CTL-07) — 화면 조작의 동작 하나(누르기, 굴리기, 키, 글 적기)를 지킬 것을 지키며 수행합니다(PC-06).
@module agent.control.input_actions

입력은 모두 입력 출구(`InputExit`)로만 나갑니다(PRE-01). 여기서는 동작을 하기 전에 아래를 확인합니다.
- 마우스 동작의 자리는 승인받은 창을 찍은 자리 안이어야 합니다.
- 그 자리의 맨 위에 프라이데이의 창이 있으면 하지 않습니다(자기 승인 단추를 스스로 누르는 길을 막음).
- 터미널 창은 다루지 않습니다(키 입력이 곧 명령 실행이라 셸 명령의 승인을 비켜 가게 됨).
- 키와 글은 지금 쓰는 창이 받으므로, 그 창이 프라이데이의 창이거나 터미널이면 하지 않습니다.
"""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass

from agent.control.input_exit import ACTOR_SCREEN_CONTROL, InputBusyError, InputExit, InputHold
from agent.control.ports import AppController, AppWindow, ControlError
from agent.control.text_entry import clean_text, is_terminal
from agent.screen.own_windows import OwnWindows
from agent.screen.ports import ScreenGrabber, Surface
from agent.screen.rects import contains
from shared.protocol.host_control import ControlErrorCode, ScreenRect
from shared.protocol.host_input import (
    MODIFIER_KEYS,
    POINTER_KINDS,
    InputActArguments,
    InputActData,
    InputActionKind,
    PointerButton,
    ScreenPoint,
)

# 마우스를 옮긴 뒤 누르기 전에, 누른 뒤 놓기 전에, 두 번 누를 때 그 사이에 쉬는 시간(초).
# 받는 프로그램이 마우스가 온 것을 알아차릴 틈입니다.
_AFTER_MOVE_SECONDS = 0.05
_HOLD_SECONDS = 0.03
_BETWEEN_CLICKS_SECONDS = 0.08

_FAILED = "입력을 내지 못했습니다: {reason}"
_OUT_OF_BOUNDS = "그 자리는 다루기로 한 창의 밖이라 누르지 않습니다."
_NO_SURFACE = "그 자리에는 창이 없습니다. 화면이 바뀌었을 수 있으니 화면을 다시 봐야 합니다."
_OWN_WINDOW = "프라이데이의 창은 화면 조작으로 다루지 않습니다."
_TERMINAL = (
    "터미널 창({name})은 화면 조작으로 다루지 않습니다. 명령을 돌리려면 셸 명령 도구를 써야 합니다."
)
_NO_FOREGROUND = "입력을 받을 창이 없습니다. 먼저 입력할 곳을 눌러야 합니다."
_NOTHING_TO_TYPE = "적을 글자가 없습니다."
_INPUT_BUSY = "다른 입력이 나가는 중입니다. 조금 뒤에 다시 해야 합니다."


@dataclass(frozen=True)
class _Target:
    """
    동작을 받을 창.

    @param window: 프로그램의 창. 알아내지 못했으면 None
    @param rect: 창의 자리. 알 수 없으면 None
    """

    window: AppWindow | None
    rect: ScreenRect | None


def _refuse(detail: str) -> ControlError:
    return ControlError(ControlErrorCode.FAILED, detail)


class InputActions:
    """화면 조작의 동작 하나를 받아, 확인한 뒤 입력 출구로 내보냅니다."""

    def __init__(
        self,
        exit_: InputExit,
        *,
        grabber: ScreenGrabber,
        apps: AppController,
        own: OwnWindows,
        pause: Callable[[float], None] = time.sleep,
    ) -> None:
        """
        @param exit_: 입력 출구
        @param grabber: 화면에 보이는 창을 앞에서부터 알아보는 구현
        @param apps: 프로그램의 창을 알아보는 구현
        @param own: 프라이데이가 띄운 창을 가리는 기준
        @param pause: 동작 사이에 쉬는 함수(테스트에서 바꿔 끼움)
        """
        self._exit = exit_
        self._grabber = grabber
        self._apps = apps
        self._own = own
        self._pause = pause

    async def act(self, arguments: InputActArguments) -> InputActData:
        """
        동작 하나를 수행합니다.

        @returns: 동작을 받은 창
        @raises ControlError: 해서는 안 되는 자리나 창이거나, 다른 입력이 나가는 중이거나, 운영체제가 막았을 때
        """
        try:
            return await asyncio.to_thread(self._act, arguments)
        except InputBusyError as error:
            raise _refuse(_INPUT_BUSY) from error
        except OSError as error:
            reason = error.strerror or str(error) or type(error).__name__
            raise _refuse(_FAILED.format(reason=reason)) from error

    def _act(self, arguments: InputActArguments) -> InputActData:
        # 1) 동작을 받을 창을 확인합니다. 해서는 안 되면 여기서 그만둡니다.
        if arguments.kind in POINTER_KINDS:
            target = self._pointer_target(arguments)
        else:
            target = self._keyboard_target()

        # 2) 입력 출구를 잡고 동작을 냅니다. 나올 때 눌린 것은 출구가 놓습니다.
        with self._exit.hold(ACTOR_SCREEN_CONTROL) as hold:
            self._perform(hold, arguments)

        # 3) 동작을 받은 창을 알립니다.
        if target.window is None:
            return InputActData(rect=target.rect)
        return InputActData(
            app_name=target.window.app_name,
            window_title=target.window.title,
            rect=target.rect,
        )

    def _pointer_target(self, arguments: InputActArguments) -> _Target:
        """마우스 동작의 자리를 확인하고, 그 자리의 맨 위 창을 찾습니다."""
        point = arguments.point
        bounds = arguments.bounds
        if point is None or bounds is None or not contains(bounds, (point.x, point.y)):
            raise _refuse(_OUT_OF_BOUNDS)

        # 1) 그 자리의 맨 위에 보이는 창을 찾습니다.
        surface = self._surface_at(point)
        if surface is None:
            raise _refuse(_NO_SURFACE)
        if self._own.is_own(surface.pid, surface.title):
            raise _refuse(_OWN_WINDOW)

        # 2) 그 창의 프로그램을 알아봅니다. 메뉴와 팝업은 같은 프로세스의 창으로 알아봅니다.
        window = self._window_of(surface)
        if window is not None and is_terminal(window.app_name):
            raise _refuse(_TERMINAL.format(name=window.app_name))
        return _Target(window=window, rect=surface.rect)

    def _surface_at(self, point: ScreenPoint) -> Surface | None:
        """
        그 자리를 누르면 클릭을 받을 맨 위의 창을 찾습니다.

        클릭을 아래 창으로 넘기는 창(프라이데이가 일하는 동안 모니터를 덮는 막)은 건너뜁니다. 덮고 있어도 클릭은
        그 아래 창이 받습니다.
        """
        for surface in self._grabber.surfaces():
            if surface.passes_clicks:
                continue
            if contains(surface.rect, (point.x, point.y)):
                return surface
        return None

    def _window_of(self, surface: Surface) -> AppWindow | None:
        windows = self._apps.windows()
        for window in windows:
            if window.handle == surface.handle:
                return window
        for window in windows:
            if window.pid == surface.pid:
                return window
        return None

    def _keyboard_target(self) -> _Target:
        """키와 글을 받을, 지금 쓰는 창을 확인합니다."""
        foreground: AppWindow | None = None
        for window in self._apps.windows():
            if window.is_foreground:
                foreground = window
                break
        if foreground is None:
            raise _refuse(_NO_FOREGROUND)
        if self._own.is_own(foreground.pid, foreground.title):
            raise _refuse(_OWN_WINDOW)
        if is_terminal(foreground.app_name):
            raise _refuse(_TERMINAL.format(name=foreground.app_name))
        return _Target(window=foreground, rect=self._apps.frame(foreground))

    def _perform(self, hold: InputHold, arguments: InputActArguments) -> None:
        """확인을 마친 동작을 기본 입력으로 나눠 냅니다."""
        kind = arguments.kind
        if kind is InputActionKind.KEYS:
            self._press_keys(hold, arguments.keys)
            return
        if kind is InputActionKind.TYPE:
            text = clean_text(arguments.text)
            if not text.strip():
                raise _refuse(_NOTHING_TO_TYPE)
            hold.type_text(text)
            return

        # 마우스 동작은 먼저 그 자리로 옮기고, 프로그램이 알아차릴 틈을 둡니다.
        point = arguments.point
        if point is None:
            raise _refuse(_OUT_OF_BOUNDS)
        hold.move(point.x, point.y)
        self._pause(_AFTER_MOVE_SECONDS)
        if kind is InputActionKind.HOVER:
            return
        if kind is InputActionKind.SCROLL:
            hold.wheel(arguments.notches)
            return
        if kind is InputActionKind.RIGHT_CLICK:
            self._click(hold, PointerButton.RIGHT)
            return
        self._click(hold, PointerButton.LEFT)
        if kind is InputActionKind.DOUBLE_CLICK:
            self._pause(_BETWEEN_CLICKS_SECONDS)
            self._click(hold, PointerButton.LEFT)

    def _click(self, hold: InputHold, button: PointerButton) -> None:
        hold.press(button)
        self._pause(_HOLD_SECONDS)
        hold.release(button)

    def _press_keys(self, hold: InputHold, keys: list[str]) -> None:
        """함께 누르는 키를 먼저 누르고, 마지막 키를 눌렀다 놓은 뒤, 거꾸로 놓습니다."""
        modifiers = [key for key in keys if key in MODIFIER_KEYS]
        main_keys = [key for key in keys if key not in MODIFIER_KEYS]
        for key in modifiers:
            hold.key_down(key)
        for key in main_keys:
            hold.key_down(key)
            self._pause(_HOLD_SECONDS)
            hold.key_up(key)
        for key in reversed(modifiers):
            hold.key_up(key)
