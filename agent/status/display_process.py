"""
@file display_process.py
@description 표시 창 관리(HST-STAT-04) — 표시 창 프로세스를 띄우고 주문을 보내는 어댑터입니다.
@module agent.status.display_process

표시 창 프로세스(`agent.status.display_host`)를 자식으로 띄우고, 떠 있어야 할 창의 목록을 표준 입력으로 보냅니다.
자식이 죽었으면 간격을 두고 다시 띄우고 마지막 주문을 다시 보냅니다. 주문에는 화면 토큰이 실려 있어
명령줄이 아니라 표준 입력으로만 넘기고, 로그에 남기지 않습니다(NF-09).
"""

import logging
import subprocess
import sys
import time
from collections.abc import Callable, Sequence

from agent.status.display_messages import DisplayAddresses, DisplayOrders
from agent.status.ports import DisplayWindow, DisplayWindows

logger = logging.getLogger(__name__)

DISPLAY_HOST_MODULE = "agent.status.display_host"
_CLOSE_WAIT_SECONDS = 3.0


def default_display_command() -> tuple[str, ...]:
    """
    표시 창 프로세스를 띄우는 기본 실행 방법. 지금 실행 중인 Python으로 띄웁니다.

    @returns: 실행 방법
    """
    return (sys.executable, "-m", DISPLAY_HOST_MODULE)


class ChildDisplayWindows:
    """표시 창 프로세스에 주문을 보내는 쪽. `DisplayWindows` 약속을 지킵니다."""

    def __init__(
        self,
        *,
        command: Sequence[str],
        addresses: DisplayAddresses,
        is_capture_excluded: bool,
        restart_seconds: float,
        are_panels_on_top: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param command: 표시 창 프로세스의 실행 방법. 셸을 거치지 않고 그대로 실행합니다.
        @param addresses: 창의 종류마다 여는 주소를 만드는 쪽
        @param is_capture_excluded: 막과 마크의 창을 화면 캡처에서 뺄지
        @param restart_seconds: 죽은 표시 창 프로세스를 다시 띄우기까지 두는 시간
        @param are_panels_on_top: 판의 창을 늘 다른 창 위에 둘지
        @param clock: 흐른 시간을 재는 시계
        """
        self._command = tuple(command)
        self._addresses = addresses
        self._is_capture_excluded = is_capture_excluded
        self._are_panels_on_top = are_panels_on_top
        self._restart_seconds = restart_seconds
        self._clock = clock
        self._process: subprocess.Popen[str] | None = None
        self._started_at: float | None = None
        self._is_closed = False

    @property
    def is_running(self) -> bool:
        """표시 창 프로세스가 지금 돌고 있는지."""
        return self._is_alive()

    def start(self) -> None:
        """표시 창 프로세스를 띄웁니다. 띄우지 못해도 호스트 에이전트는 계속 돕니다."""
        self._spawn()

    def show(self, windows: Sequence[DisplayWindow]) -> None:
        """
        떠 있어야 할 창의 목록을 표시 창 프로세스에 보냅니다.

        @param windows: 떠 있어야 할 창 모두
        """
        if self._is_closed:
            return
        orders = DisplayOrders(
            windows=tuple(self._addresses.order_of(window) for window in windows),
            is_capture_excluded=self._is_capture_excluded,
            are_panels_on_top=self._are_panels_on_top,
            ready_url=self._addresses.ready_url,
        )
        # 죽어 있으면 간격을 두고 다시 띄웁니다. 새로 뜬 프로세스는 이 주문으로 창을 모두 다시 만듭니다.
        if not self._is_alive() and not self._respawn():
            return
        self._write(orders.model_dump_json())

    def set_capture_excluded(self, is_excluded: bool) -> None:
        """
        막과 마크의 창을 화면 캡처에서 뺄지를 바꿉니다. 다음 주문부터 실어 보냅니다.

        @param is_excluded: 빼면 True
        """
        self._is_capture_excluded = is_excluded

    def set_panels_on_top(self, is_on_top: bool) -> None:
        """
        판의 창을 늘 다른 창 위에 둘지를 바꿉니다. 다음 주문부터 실어 보냅니다.

        @param is_on_top: 늘 위에 두면 True
        """
        self._are_panels_on_top = is_on_top

    def close(self) -> None:
        """표준 입력을 닫아 창을 모두 닫게 하고, 끝나기를 잠깐 기다립니다."""
        self._is_closed = True
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
            process.wait(timeout=_CLOSE_WAIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()

    def _is_alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _respawn(self) -> bool:
        """
        다시 띄울 때가 됐으면 띄웁니다.

        @returns: 띄웠으면 True
        """
        is_due = (
            self._started_at is None or self._clock() - self._started_at >= self._restart_seconds
        )
        if not is_due:
            return False
        if self._process is not None:
            logger.warning("표시 창 프로세스가 끝나 있어 다시 띄웁니다")
        return self._spawn()

    def _spawn(self) -> bool:
        self._started_at = self._clock()
        try:
            self._process = subprocess.Popen(  # noqa: S603 - 설정에서 정한 실행 방법을 셸 없이 띄웁니다.
                self._command, stdin=subprocess.PIPE, text=True, encoding="utf-8"
            )
        except OSError:
            self._process = None
            logger.exception("표시 창 프로세스를 띄우지 못했습니다")
            return False
        return True

    def _write(self, line: str) -> None:
        process = self._process
        if process is None or process.stdin is None:
            return
        try:
            process.stdin.write(line + "\n")
            process.stdin.flush()
        except OSError:
            # 그 사이에 죽었습니다. 다음 주문에서 다시 띄웁니다.
            logger.warning("표시 창 프로세스에 주문을 보내지 못했습니다")


def build_display_windows(
    *,
    addresses: DisplayAddresses,
    is_capture_excluded: bool,
    restart_seconds: float,
    are_panels_on_top: bool = True,
    command: Sequence[str] | None = None,
) -> DisplayWindows | None:
    """
    이 운영체제의 표시 창을 만듭니다.

    @param addresses: 창의 종류마다 여는 주소를 만드는 쪽
    @param is_capture_excluded: 막과 마크의 창을 화면 캡처에서 뺄지
    @param restart_seconds: 죽은 표시 창 프로세스를 다시 띄우기까지 두는 시간
    @param are_panels_on_top: 판의 창을 늘 다른 창 위에 둘지
    @param command: 표시 창 프로세스의 실행 방법. 없으면 기본 실행 방법
    @returns: 표시 창. Windows가 아니고 실행 방법도 정하지 않았으면 None
    """
    if command is None and sys.platform != "win32":
        return None
    return ChildDisplayWindows(
        command=command or default_display_command(),
        addresses=addresses,
        is_capture_excluded=is_capture_excluded,
        restart_seconds=restart_seconds,
        are_panels_on_top=are_panels_on_top,
    )
