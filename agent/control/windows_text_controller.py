"""
@file windows_text_controller.py
@description PC 제어와 조회(HST-CTL-07) — Windows에서 지금 쓰는 창에 글을 적고 클립보드를 다룹니다(PC-09).
@module agent.control.windows_text_controller

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_text_controller`가 None을 내줌).
- 글은 키보드 배열이나 한영 상태와 상관없이 글자 그대로 넣습니다(유니코드 입력).
- 줄바꿈은 Shift+Enter로 넣습니다. 메신저에서 Enter는 보내기이기 때문입니다.
"""

import sys
from dataclasses import dataclass
from enum import StrEnum

from agent.control.ports import TextController

_LINE_BREAK = "\n"
_UTF16_UNIT_BYTES = 2


class StrokeKind(StrEnum):
    """키 입력 하나의 종류."""

    UNIT = "unit"
    LINE_BREAK = "line_break"


@dataclass(frozen=True)
class Stroke:
    """
    키 입력 하나.

    @param kind: 글자 조각인지 줄바꿈인지
    @param unit: 글자 조각이면 UTF-16 단위 값, 줄바꿈이면 0
    """

    kind: StrokeKind
    unit: int = 0


def typing_plan(text: str) -> list[Stroke]:
    """
    글을 차례로 넣을 키 입력으로 나눕니다.

    @param text: 적을 글(줄바꿈은 \\n)
    @returns: 키 입력의 목록. 한 글자가 UTF-16 단위 둘인 글자(그림 문자 등)는 둘로 나뉩니다.
    """
    strokes: list[Stroke] = []
    for letter in text:
        if letter == _LINE_BREAK:
            strokes.append(Stroke(StrokeKind.LINE_BREAK))
            continue
        encoded = letter.encode("utf-16-le")
        for start in range(0, len(encoded), _UTF16_UNIT_BYTES):
            unit = int.from_bytes(encoded[start : start + _UTF16_UNIT_BYTES], "little")
            strokes.append(Stroke(StrokeKind.UNIT, unit))
    return strokes


def build_text_controller() -> TextController | None:
    """
    이 운영체제에서 글을 적고 클립보드를 다루는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(받아 적기와 클립보드 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsTextController()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import time
    from ctypes import wintypes

    _INPUT_KEYBOARD = 1
    _KEYEVENTF_KEYUP = 0x0002
    _KEYEVENTF_UNICODE = 0x0004
    _VK_SHIFT = 0x10
    _VK_RETURN = 0x0D
    _CF_UNICODETEXT = 13
    _GMEM_MOVEABLE = 0x0002
    # 한 번에 넣는 키 입력의 수와, 묶음 사이에 쉬는 시간(초). 받는 프로그램이 따라올 틈입니다.
    _STROKES_PER_BATCH = 40
    _BATCH_PAUSE_SECONDS = 0.01
    # 다른 프로그램이 클립보드를 쓰고 있을 때 다시 해 보는 횟수와 간격(초).
    _CLIPBOARD_TRIES = 6
    _CLIPBOARD_RETRY_SECONDS = 0.05
    _WIDE_CHAR_BYTES = ctypes.sizeof(ctypes.c_wchar)

    class _KeyboardInput(ctypes.Structure):
        _fields_ = (
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        )

    class _MouseInput(ctypes.Structure):
        # 쓰지는 않지만, 입력 구조체의 크기가 Windows가 기대하는 값이 되려면 있어야 합니다.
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
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT
    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = ctypes.c_void_p
    _user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    _user32.SetClipboardData.restype = ctypes.c_void_p
    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = ctypes.c_void_p
    _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalFree.restype = ctypes.c_void_p

    def _last_error() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    def _key(virtual_key: int, scan: int, flags: int) -> _Input:
        entry = _Input()
        entry.type = _INPUT_KEYBOARD
        entry.ki = _KeyboardInput(virtual_key, scan, flags, 0, 0)
        return entry

    def _inputs_of(stroke: Stroke) -> list[_Input]:
        """키 입력 하나를 누르고 떼는 Windows 입력으로 옮깁니다."""
        if stroke.kind is StrokeKind.LINE_BREAK:
            return [
                _key(_VK_SHIFT, 0, 0),
                _key(_VK_RETURN, 0, 0),
                _key(_VK_RETURN, 0, _KEYEVENTF_KEYUP),
                _key(_VK_SHIFT, 0, _KEYEVENTF_KEYUP),
            ]
        return [
            _key(0, stroke.unit, _KEYEVENTF_UNICODE),
            _key(0, stroke.unit, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP),
        ]

    def _send(entries: list[_Input]) -> None:
        """
        입력 묶음을 Windows에 넣습니다.

        @raises OSError: 다 넣지 못했을 때(권한이 더 높은 창이 받는 중이면 Windows가 막음)
        """
        count = len(entries)
        batch = (_Input * count)(*entries)
        sent = _user32.SendInput(count, batch, ctypes.sizeof(_Input))
        if sent != count:
            raise _last_error()

    def _open_clipboard() -> None:
        """
        클립보드를 엽니다. 다른 프로그램이 쓰는 중이면 조금 기다렸다 다시 해 봅니다.

        @raises OSError: 끝내 열지 못했을 때
        """
        for attempt in range(_CLIPBOARD_TRIES):
            if _user32.OpenClipboard(None):
                return
            if attempt + 1 < _CLIPBOARD_TRIES:
                time.sleep(_CLIPBOARD_RETRY_SECONDS)
        raise _last_error()

    class WindowsTextController:
        """Windows에서 글을 적고 클립보드를 다루는 구현."""

        def type_text(self, text: str) -> None:
            """지금 쓰는 창의 커서 자리에 글을 적습니다. 줄바꿈은 Shift+Enter로 넣습니다."""
            strokes = typing_plan(text)
            for start in range(0, len(strokes), _STROKES_PER_BATCH):
                entries: list[_Input] = []
                for stroke in strokes[start : start + _STROKES_PER_BATCH]:
                    entries.extend(_inputs_of(stroke))
                _send(entries)
                time.sleep(_BATCH_PAUSE_SECONDS)

        def clipboard_text(self) -> str | None:
            """클립보드의 글을 읽습니다. 비었거나 글이 아닌 것이 들어 있으면 None."""
            if not _user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return None
            _open_clipboard()
            try:
                handle = _user32.GetClipboardData(_CF_UNICODETEXT)
                if not handle:
                    return None
                address = _kernel32.GlobalLock(handle)
                if not address:
                    raise _last_error()
                try:
                    return ctypes.wstring_at(address)
                finally:
                    _kernel32.GlobalUnlock(handle)
            finally:
                _user32.CloseClipboard()

        def set_clipboard_text(self, text: str) -> None:
            """클립보드의 내용을 이 글로 바꿉니다."""
            buffer = ctypes.create_unicode_buffer(text)
            size = ctypes.sizeof(buffer)
            handle = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, size)
            if not handle:
                raise _last_error()
            address = _kernel32.GlobalLock(handle)
            if not address:
                _kernel32.GlobalFree(handle)
                raise _last_error()
            ctypes.memmove(address, buffer, size)
            _kernel32.GlobalUnlock(handle)

            _open_clipboard()
            try:
                # 넘겨준 뒤에는 Windows가 이 메모리를 맡습니다. 넘기지 못했을 때만 직접 풉니다.
                if not _user32.EmptyClipboard() or not _user32.SetClipboardData(
                    _CF_UNICODETEXT, handle
                ):
                    error = _last_error()
                    _kernel32.GlobalFree(handle)
                    raise error
            finally:
                _user32.CloseClipboard()
