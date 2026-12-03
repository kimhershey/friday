"""
@file windows_input_device.py
@description PC 제어와 조회(HST-CTL-07) — Windows에서 마우스와 키 입력을 넣습니다(PRE-01, PC-06).
@module agent.control.windows_input_device

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_input_device`가 None을 내줌).
이 구현은 입력 출구(`InputExit`)만 부릅니다.
"""

import sys

from agent.control.ports import InputDevice
from shared.protocol.host_control import ScreenRect
from shared.protocol.host_input import INPUT_KEYS

# Windows가 마우스의 절대 자리를 받는 눈금. 모든 모니터를 잇는 화면의 왼쪽 위가 0, 오른쪽 아래가 이 값입니다.
ABSOLUTE_MAX = 65535
# 휠 한 칸의 크기.
WHEEL_DELTA = 120

_LETTER_A = 0x41
_DIGIT_0 = 0x30
_F1 = 0x70
_NAMED_VIRTUAL_KEYS: dict[str, int] = {
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "enter": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "space": 0x20,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "page_down": 0x22,
}
# 숫자 판의 같은 키와 가르려면 "확장 키"라고 알려야 하는 키.
_EXTENDED_KEYS = frozenset(
    {"delete", "up", "down", "left", "right", "home", "end", "page_up", "page_down"}
)


def virtual_key(key: str) -> int:
    """
    키의 이름을 Windows의 가상 키 값으로 옮깁니다.

    @param key: 키의 이름(`shared.protocol.host_input.INPUT_KEYS`)
    @raises ValueError: 누를 수 없는 키일 때
    """
    if key not in INPUT_KEYS:
        raise ValueError(f"누를 수 없는 키입니다: {key}")
    named = _NAMED_VIRTUAL_KEYS.get(key)
    if named is not None:
        return named
    if len(key) == 1 and key.isalpha():
        return _LETTER_A + ord(key) - ord("a")
    if len(key) == 1 and key.isdigit():
        return _DIGIT_0 + int(key)
    # 남은 것은 f1 ~ f12입니다.
    return _F1 + int(key[1:]) - 1


def is_extended(key: str) -> bool:
    """확장 키라고 알려야 하는 키인지 봅니다."""
    return key in _EXTENDED_KEYS


def absolute_position(x: int, y: int, desktop: ScreenRect) -> tuple[int, int]:
    """
    화면 위의 자리를 Windows가 받는 절대 눈금으로 옮깁니다.

    @param x: 가로 자리(모든 모니터를 잇는 좌표계)
    @param y: 세로 자리
    @param desktop: 모든 모니터를 잇는 화면의 자리
    @returns: 0부터 `ABSOLUTE_MAX`까지의 가로, 세로 눈금
    @raises ValueError: 자리가 화면의 밖일 때
    """
    is_inside_x = desktop.left <= x < desktop.left + desktop.width
    is_inside_y = desktop.top <= y < desktop.top + desktop.height
    if not (is_inside_x and is_inside_y):
        raise ValueError("화면의 밖은 가리킬 수 없습니다")
    return (
        _scale(x - desktop.left, desktop.width),
        _scale(y - desktop.top, desktop.height),
    )


def _scale(offset: int, size: int) -> int:
    """화소 하나의 가운데를 가리키게 눈금으로 옮깁니다."""
    if size <= 1:
        return 0
    return round(offset * ABSOLUTE_MAX / (size - 1))


def build_input_device() -> InputDevice | None:
    """
    이 운영체제에서 마우스와 키 입력을 넣는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(화면 조작의 입력 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsInputDevice()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    from shared.protocol.host_input import PointerButton

    _INPUT_MOUSE = 0
    _INPUT_KEYBOARD = 1
    _KEYEVENTF_EXTENDEDKEY = 0x0001
    _KEYEVENTF_KEYUP = 0x0002
    _MOUSEEVENTF_MOVE = 0x0001
    _MOUSEEVENTF_WHEEL = 0x0800
    _MOUSEEVENTF_VIRTUALDESK = 0x4000
    _MOUSEEVENTF_ABSOLUTE = 0x8000
    # 버튼마다 누름과 놓음의 값.
    _BUTTON_FLAGS: dict[PointerButton, tuple[int, int]] = {
        PointerButton.LEFT: (0x0002, 0x0004),
        PointerButton.RIGHT: (0x0008, 0x0010),
        PointerButton.MIDDLE: (0x0020, 0x0040),
    }
    _SM_XVIRTUALSCREEN = 76
    _SM_YVIRTUALSCREEN = 77
    _SM_CXVIRTUALSCREEN = 78
    _SM_CYVIRTUALSCREEN = 79
    _DWORD_MASK = 0xFFFFFFFF
    # 모니터마다 배율이 달라도 실제 화소로 자리를 주고받게 합니다.
    _DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

    class _KeyboardInput(ctypes.Structure):
        _fields_ = (
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        )

    class _MouseInput(ctypes.Structure):
        _fields_ = (
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        )

    class _InputUnion(ctypes.Union):
        _fields_ = (("ki", _KeyboardInput), ("mi", _MouseInput))

    class _Input(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = (("type", wintypes.DWORD), ("u", _InputUnion))

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p

    def _send(entry: _Input) -> None:
        """
        입력 하나를 Windows에 넣습니다.

        @raises OSError: 넣지 못했을 때(권한이 더 높은 창이 받는 중이면 Windows가 막음)
        """
        batch = (_Input * 1)(entry)
        sent = _user32.SendInput(1, batch, ctypes.sizeof(_Input))
        if sent != 1:
            raise ctypes.WinError(ctypes.get_last_error())

    def _mouse(flags: int, *, dx: int = 0, dy: int = 0, data: int = 0) -> _Input:
        entry = _Input()
        entry.type = _INPUT_MOUSE
        entry.mi = _MouseInput(dx, dy, data & _DWORD_MASK, flags, 0, 0)
        return entry

    def _key(key: str, *, is_up: bool) -> _Input:
        flags = 0
        if is_extended(key):
            flags |= _KEYEVENTF_EXTENDEDKEY
        if is_up:
            flags |= _KEYEVENTF_KEYUP
        entry = _Input()
        entry.type = _INPUT_KEYBOARD
        entry.ki = _KeyboardInput(virtual_key(key), 0, flags, 0, 0)
        return entry

    def _desktop() -> ScreenRect:
        """모든 모니터를 잇는 화면의 자리를 읽습니다. 모니터를 꽂거나 뽑으면 바뀌므로 부를 때마다 읽습니다."""
        _user32.SetThreadDpiAwarenessContext(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        return ScreenRect(
            left=_user32.GetSystemMetrics(_SM_XVIRTUALSCREEN),
            top=_user32.GetSystemMetrics(_SM_YVIRTUALSCREEN),
            width=_user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN),
            height=_user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN),
        )

    class WindowsInputDevice:
        """Windows에서 마우스와 키 입력을 넣는 구현."""

        def move_pointer(self, x: int, y: int) -> None:
            """마우스를 화면 위의 자리로 옮깁니다."""
            try:
                dx, dy = absolute_position(x, y, _desktop())
            except ValueError as error:
                raise OSError(str(error)) from error
            flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
            _send(_mouse(flags, dx=dx, dy=dy))

        def press_button(self, button: PointerButton) -> None:
            """마우스의 버튼을 누릅니다."""
            _send(_mouse(_BUTTON_FLAGS[button][0]))

        def release_button(self, button: PointerButton) -> None:
            """마우스의 버튼을 놓습니다."""
            _send(_mouse(_BUTTON_FLAGS[button][1]))

        def turn_wheel(self, notches: int) -> None:
            """휠을 굴립니다. 양수는 위로, 음수는 아래로."""
            _send(_mouse(_MOUSEEVENTF_WHEEL, data=notches * WHEEL_DELTA))

        def press_key(self, key: str) -> None:
            """키를 누릅니다."""
            _send(_key(key, is_up=False))

        def release_key(self, key: str) -> None:
            """키를 놓습니다."""
            _send(_key(key, is_up=True))
