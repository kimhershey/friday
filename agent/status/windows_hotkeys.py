"""
@file windows_hotkeys.py
@description 상태 표시와 긴급 정지(HST-STAT-02) — Windows의 전역 단축키를 등록하고, 눌리면 시킬 일을 넘깁니다(UI-19, NF-11).
@module agent.status.windows_hotkeys

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_hotkey_registrar`가 None을 내줌).

Windows는 단축키가 눌린 것을 등록한 스레드의 메시지 큐로 알려 줍니다. 그래서 스레드 하나가 등록과
받기를 모두 맡고, 다른 스레드의 등록 요청은 큐에 넣은 뒤 이 스레드를 깨워 처리하게 합니다.
"""

import sys

from agent.status.ports import HotkeyRegistrar


def build_hotkey_registrar() -> HotkeyRegistrar | None:
    """
    이 운영체제에서 전역 단축키를 다루는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(단축키를 듣지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsHotkeyRegistrar()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import logging
    import queue
    import threading
    from ctypes import wintypes
    from dataclasses import dataclass, field

    from agent.status.hotkey_codes import HotkeyCodes, hotkey_codes
    from agent.status.hotkey_table import HotkeyTable
    from agent.status.ports import HostCommand, Submit
    from shared.domain.hotkey import InvalidKeyComboError, parse_key_combo

    logger = logging.getLogger(__name__)

    _WM_QUIT = 0x0012
    _WM_HOTKEY = 0x0312
    # 등록 요청이 큐에 들어왔다고 이 스레드를 깨우는 메시지.
    _WM_REQUEST = 0x8000 + 1
    # 누르고 있어도 한 번만 알립니다.
    _MOD_NOREPEAT = 0x4000
    # 스레드가 뜨기를, 등록의 답을, 스레드가 끝나기를 기다리는 시간(초).
    _WAIT_SECONDS = 3.0

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.RegisterHotKey.restype = wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.GetMessageW.restype = ctypes.c_int
    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.PeekMessageW.restype = wintypes.BOOL
    _user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.PostThreadMessageW.restype = wintypes.BOOL
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    @dataclass
    class _Request:
        """다른 스레드가 맡긴 등록 요청 하나."""

        command: HostCommand
        # 등록할 값. 그 일의 단축키를 없애는 요청이면 None
        codes: HotkeyCodes | None
        done: threading.Event = field(default_factory=threading.Event)
        is_registered: bool = False

    def _register_key(key_id: int, codes: HotkeyCodes) -> bool:
        modifiers = codes.modifiers | _MOD_NOREPEAT
        return bool(_user32.RegisterHotKey(None, key_id, modifiers, codes.virtual_key))

    def _unregister_key(key_id: int) -> None:
        _user32.UnregisterHotKey(None, key_id)

    class WindowsHotkeyRegistrar:
        """Windows의 전역 단축키를 등록하고 듣는 구현."""

        def __init__(self) -> None:
            self._submit: Submit | None = None
            self._thread: threading.Thread | None = None
            self._thread_id = 0
            self._ready = threading.Event()
            self._requests: queue.Queue[_Request] = queue.Queue()
            # 표는 단축키 스레드만 만집니다.
            self._table = HotkeyTable(register=_register_key, unregister=_unregister_key)

        def start(self, submit: Submit) -> None:
            """단축키를 듣는 스레드를 띄웁니다."""
            self._submit = submit
            self._thread = threading.Thread(target=self._run, name="friday-hotkeys", daemon=True)
            self._thread.start()
            if not self._ready.wait(_WAIT_SECONDS):
                logger.warning("단축키를 듣는 스레드가 뜨지 않았습니다")

        def register(self, command: HostCommand, keys: str) -> bool:
            """그 일의 단축키를 등록합니다. 잡지 못하면 옛 키를 그대로 둡니다."""
            if not self._ready.is_set():
                return False
            try:
                codes = hotkey_codes(parse_key_combo(keys))
            except InvalidKeyComboError:
                return False

            return self._ask(_Request(command=command, codes=codes))

        def unregister(self, command: HostCommand) -> None:
            """그 일의 단축키를 놓습니다."""
            if not self._ready.is_set():
                return
            self._ask(_Request(command=command, codes=None))

        def _ask(self, request: _Request) -> bool:
            """단축키 스레드에 요청을 맡기고 답을 기다립니다."""
            self._requests.put(request)
            if not _user32.PostThreadMessageW(self._thread_id, _WM_REQUEST, 0, 0):
                return False
            if not request.done.wait(_WAIT_SECONDS):
                return False
            return request.is_registered

        def close(self) -> None:
            """듣기를 그만두고 등록한 단축키를 모두 놓습니다."""
            thread = self._thread
            if thread is None or not self._ready.is_set():
                return
            _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            thread.join(_WAIT_SECONDS)
            self._thread = None

        def _run(self) -> None:
            """단축키 스레드: 등록 요청을 처리하고, 눌린 단축키의 일을 넘깁니다."""
            self._thread_id = _kernel32.GetCurrentThreadId()
            message = wintypes.MSG()
            # 메시지 큐는 처음 읽을 때 생깁니다. 만든 뒤에 준비됐다고 알립니다.
            _user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
            self._ready.set()
            try:
                while _user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                    if message.message == _WM_HOTKEY:
                        self._on_pressed(int(message.wParam))
                    elif message.message == _WM_REQUEST:
                        self._apply_requests()
            finally:
                self._table.clear()
                self._ready.clear()

        def _on_pressed(self, key_id: int) -> None:
            command = self._table.command_of(key_id)
            if command is None or self._submit is None:
                return
            self._submit(command)

        def _apply_requests(self) -> None:
            """큐에 쌓인 등록 요청을 모두 처리합니다."""
            while True:
                try:
                    request = self._requests.get_nowait()
                except queue.Empty:
                    return
                if request.codes is None:
                    self._table.remove(request.command)
                else:
                    request.is_registered = self._table.set(request.command, request.codes)
                request.done.set()
