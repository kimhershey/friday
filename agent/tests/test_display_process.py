"""
@file test_display_process.py
@description 표시 창 관리(HST-STAT-04) — 표시 창 프로세스를 띄우고 주문을 보내는 어댑터를 작은 자식 프로세스로 확인합니다.
@module agent.tests.test_display_process
"""

import sys
import time
from collections.abc import Callable
from pathlib import Path

from agent.status.display_messages import DisplayAddresses, DisplayOrders
from agent.status.display_process import (
    DISPLAY_HOST_MODULE,
    ChildDisplayWindows,
    build_display_windows,
    default_display_command,
)
from agent.status.ports import DisplayWindow, WindowKind
from agent.tests.display_fakes import FakeClock
from shared.protocol.host_control import ScreenRect

_MAIN_TOKEN = "m" * 43
_OVERLAY_TOKEN = "o" * 43
_ADDRESSES = DisplayAddresses(
    web_base_url="http://127.0.0.1:3000", main_token=_MAIN_TOKEN, overlay_token=_OVERLAY_TOKEN
)
# 받은 줄을 파일에 옮겨 적는 자식. `.die` 파일이 있으면 한 줄을 받고 죽고, 입력이 끊기면 "closed"를 적습니다.
_CHILD = """
import pathlib, sys
out = pathlib.Path(sys.argv[1])
for line in sys.stdin:
    with out.open("a", encoding="utf-8") as file:
        file.write(line)
    if out.with_suffix(".die").exists():
        sys.exit(1)
with out.open("a", encoding="utf-8") as file:
    file.write("closed\\n")
"""
_WAIT_SECONDS = 10.0


def _window(*, visible: bool) -> DisplayWindow:
    rect = ScreenRect(left=0, top=0, width=1920, height=1080)
    return DisplayWindow(key="overlay-0", kind=WindowKind.OVERLAY, rect=rect, is_visible=visible)


def _windows(out: Path, clock: FakeClock) -> ChildDisplayWindows:
    return ChildDisplayWindows(
        command=(sys.executable, "-c", _CHILD, str(out)),
        addresses=_ADDRESSES,
        is_capture_excluded=True,
        restart_seconds=5.0,
        clock=clock,
    )


def _wait(condition: Callable[[], bool]) -> None:
    """자식 프로세스가 따라올 때까지 잠깐씩 기다립니다."""
    deadline = time.monotonic() + _WAIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "자식 프로세스가 제때 따라오지 않았습니다"
        time.sleep(0.01)


def _is_running(windows: ChildDisplayWindows) -> bool:
    """자식이 지금 도는지. 타입 검사가 앞의 확인으로 값을 좁혀 두지 않게 함수로 읽습니다."""
    return windows.is_running


def _lines(out: Path) -> list[str]:
    if not out.exists():
        return []
    return out.read_text(encoding="utf-8").splitlines()


def test_orders_reach_the_child_and_closing_ends_it(tmp_path: Path) -> None:
    out = tmp_path / "orders.txt"
    windows = _windows(out, FakeClock())

    windows.start()
    windows.show([_window(visible=True)])
    _wait(lambda: len(_lines(out)) == 1)

    orders = DisplayOrders.model_validate_json(_lines(out)[0])
    assert orders.is_capture_excluded
    assert orders.ready_url == "http://127.0.0.1:3000/api/health/live"
    assert [(order.key, order.is_visible) for order in orders.windows] == [("overlay-0", True)]
    # 화면 토큰은 주문에만 실립니다. 실행 방법에는 넣지 않습니다.
    assert _OVERLAY_TOKEN in orders.windows[0].url
    assert _is_running(windows)

    # 화면 캡처에서 뺄지를 바꾸면 다음 주문부터 실립니다(UI-12).
    windows.set_capture_excluded(False)
    windows.show([_window(visible=True)])
    _wait(lambda: len(_lines(out)) == 2)
    assert not DisplayOrders.model_validate_json(_lines(out)[1]).is_capture_excluded

    windows.close()
    assert _lines(out)[-1] == "closed"
    assert not _is_running(windows)

    # 닫은 뒤의 주문은 버립니다.
    windows.show([_window(visible=False)])
    assert len(_lines(out)) == 3


def test_a_dead_child_is_started_again_after_a_while(tmp_path: Path) -> None:
    out = tmp_path / "orders.txt"
    clock = FakeClock()
    windows = _windows(out, clock)
    windows.start()

    # 자식이 한 줄을 받고 죽습니다.
    die = out.with_suffix(".die")
    die.touch()
    windows.show([_window(visible=False)])
    _wait(lambda: not _is_running(windows))
    die.unlink()

    # 바로 다시 띄우지는 않습니다.
    clock.now += 1.0
    windows.show([_window(visible=True)])
    assert not _is_running(windows)
    assert len(_lines(out)) == 1

    # 간격이 지나면 다시 띄우고 지금의 주문을 보냅니다.
    clock.now += 5.0
    windows.show([_window(visible=True)])
    assert _is_running(windows)
    _wait(lambda: len(_lines(out)) == 2)
    assert DisplayOrders.model_validate_json(_lines(out)[1]).windows[0].is_visible

    windows.close()


def test_a_child_that_cannot_start_does_not_stop_the_agent(tmp_path: Path) -> None:
    windows = ChildDisplayWindows(
        command=(str(tmp_path / "missing-program"),),
        addresses=_ADDRESSES,
        is_capture_excluded=True,
        restart_seconds=5.0,
        clock=FakeClock(),
    )

    windows.start()
    windows.show([_window(visible=True)])
    windows.close()

    assert not _is_running(windows)


def test_the_default_child_is_the_display_host_run_by_this_python() -> None:
    assert default_display_command() == (sys.executable, "-m", DISPLAY_HOST_MODULE)


def test_display_windows_exist_only_on_windows_or_with_a_given_command() -> None:
    without_command = build_display_windows(
        addresses=_ADDRESSES, is_capture_excluded=True, restart_seconds=5.0
    )
    with_command = build_display_windows(
        addresses=_ADDRESSES,
        is_capture_excluded=True,
        restart_seconds=5.0,
        command=[sys.executable, "-c", "pass"],
    )

    assert without_command is None
    assert isinstance(with_command, ChildDisplayWindows)
