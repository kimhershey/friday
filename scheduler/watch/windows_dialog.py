"""
@file windows_dialog.py
@description 프로세스 감시(SCH-WATCH) — Windows의 알림 창(메시지 상자)으로 사용자에게 알립니다(PW-07).
@module scheduler.watch.windows_dialog

작업 실행기는 로그인한 사용자의 세션에서 돌므로 창을 직접 띄울 수 있습니다. 창은 따로 둔 스레드에서
띄워 감시를 멈추지 않고, 앞서 띄운 창을 사용자가 닫기 전에는 새 창을 겹쳐 띄우지 않습니다.
"""

import sys
import threading
from collections.abc import Callable

from scheduler.watch.ports import TroubleDialog

# 창을 띄우고 사용자가 닫을 때까지 기다리는 함수(제목, 글).
ShowBlocking = Callable[[str, str], None]


class BackgroundDialog:
    """
    알림 창을 따로 둔 스레드에서 띄웁니다. 앞서 띄운 창이 떠 있는 동안에는 새 창을 띄우지 않습니다.

    @param show_blocking: 창을 띄우고 사용자가 닫을 때까지 기다리는 함수
    """

    def __init__(self, show_blocking: ShowBlocking) -> None:
        self._show_blocking = show_blocking
        # 창이 떠 있는 동안 잡고 있는 자물쇠. 잡혀 있으면 새 창을 띄우지 않습니다.
        self._open = threading.Lock()

    def show(self, title: str, message: str) -> None:
        """창을 띄우고 바로 돌아옵니다. 앞서 띄운 창이 아직 떠 있으면 아무 일도 하지 않습니다."""
        if not self._open.acquire(blocking=False):
            return
        # 작업 실행기가 끝날 때 창도 함께 닫히도록 데몬 스레드로 둡니다.
        thread = threading.Thread(
            target=self._run, args=(title, message), name="friday-trouble-dialog", daemon=True
        )
        thread.start()

    def _run(self, title: str, message: str) -> None:
        """창을 띄우고 닫힐 때까지 기다린 뒤 자물쇠를 놓습니다."""
        try:
            self._show_blocking(title, message)
        finally:
            self._open.release()


def build_trouble_dialog() -> TroubleDialog | None:
    """
    이 운영체제의 알림 창을 만듭니다.

    @returns: Windows면 메시지 상자를 띄우는 구현, 그 밖이면 None
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return BackgroundDialog(_show_message_box)
    else:
        return None


if sys.platform == "win32":
    import ctypes

    # MB_OK | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST: 경고음과 함께 다른 창 위에 띄웁니다.
    _MB_FLAGS = 0x00000000 | 0x00000030 | 0x00010000 | 0x00040000

    def _show_message_box(title: str, message: str) -> None:
        """Windows의 메시지 상자를 띄우고 사용자가 닫을 때까지 기다립니다."""
        ctypes.windll.user32.MessageBoxW(None, message, title, _MB_FLAGS)
