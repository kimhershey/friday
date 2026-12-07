"""
@file test_trouble_notifier.py
@description 구성 요소가 거듭 멈추면 알림 창으로 알리는 구현(PW-07)을 가짜 창으로 확인합니다.
@module scheduler.tests.test_trouble_notifier
"""

import threading
from pathlib import Path

import pytest

from scheduler.tests.fakes import ManualClock
from scheduler.watch.registry import ExecutionUnitSpec
from scheduler.watch.trouble import UserFailureNotifier, component_of
from scheduler.watch.windows_dialog import BackgroundDialog, build_trouble_dialog
from shared.domain.component_trouble import TroubledComponent, trouble_title

_RETRY_SECONDS = 300.0
_REPEAT_SECONDS = 3600.0


class _RecordingDialog:
    """띄워 달라고 한 창을 적어 두는 가짜."""

    def __init__(self) -> None:
        self.shown: list[tuple[str, str]] = []
        self.is_broken = False

    def show(self, title: str, message: str) -> None:
        if self.is_broken:
            raise OSError("시험용 오류")
        self.shown.append((title, message))


def _notifier(
    dialog: _RecordingDialog | None, clock: ManualClock | None = None, *, locale: str = "ko"
) -> UserFailureNotifier:
    return UserFailureNotifier(
        dialog=dialog,
        locale=locale,
        retry_seconds=_RETRY_SECONDS,
        repeat_seconds=_REPEAT_SECONDS,
        clock=clock if clock is not None else ManualClock(),
    )


def _spec(name: str) -> ExecutionUnitSpec:
    return ExecutionUnitSpec(
        unit_id="EU-00", name=name, command=("run",), working_dir=Path(), start_order=1
    )


@pytest.mark.parametrize(
    ("unit_name", "component"),
    [
        ("backend", TroubledComponent.BACKEND),
        ("web", TroubledComponent.WEB),
        ("agent", TroubledComponent.HOST_AGENT),
        ("llama-chat_main", TroubledComponent.CHAT_MODEL),
        ("llama-trial", TroubledComponent.CHAT_MODEL),
        ("stt", TroubledComponent.SPEECH_RECOGNITION),
        ("tts", TroubledComponent.SPEECH_SYNTHESIS),
        ("something-new", TroubledComponent.OTHER),
    ],
)
def test_units_are_told_apart_by_their_names(unit_name: str, component: TroubledComponent) -> None:
    assert component_of(unit_name) is component


async def test_a_repeated_failure_opens_a_dialog_that_names_the_component() -> None:
    dialog = _RecordingDialog()

    await _notifier(dialog).notify_repeated_failure(_spec("backend"), 5)

    assert len(dialog.shown) == 1
    title, message = dialog.shown[0]
    assert title == trouble_title("ko")
    assert message.startswith("백엔드가 5번 거듭 멈췄습니다. 5분 뒤에 다시 띄웁니다.")


async def test_the_dialog_follows_the_display_language() -> None:
    dialog = _RecordingDialog()

    await _notifier(dialog, locale="en").notify_unit("llama-chat_main", 5)

    assert dialog.shown[0][0] == trouble_title("en")
    assert dialog.shown[0][1].startswith("The chat model server stopped 5 times in a row.")


async def test_the_same_unit_is_not_shown_again_until_the_repeat_time_passes() -> None:
    dialog = _RecordingDialog()
    clock = ManualClock()
    notifier = _notifier(dialog, clock)

    await notifier.notify_unit("stt", 5)
    clock.advance(_REPEAT_SECONDS - 1)
    await notifier.notify_unit("stt", 5)
    # 다른 구성 요소는 따로 셉니다.
    await notifier.notify_unit("tts", 5)
    too_early = len(dialog.shown)
    clock.advance(2)
    await notifier.notify_unit("stt", 5)

    assert too_early == 2
    assert len(dialog.shown) == 3


async def test_without_a_dialog_the_failure_is_only_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("ERROR"):
        await _notifier(None).notify_unit("agent", 5)

    assert "agent가 반복해서 실패했습니다(5회)" in caplog.text


async def test_a_dialog_that_cannot_open_does_not_stop_the_watch() -> None:
    dialog = _RecordingDialog()
    dialog.is_broken = True

    await _notifier(dialog).notify_unit("web", 5)

    assert dialog.shown == []


def test_there_is_no_dialog_outside_windows() -> None:
    assert build_trouble_dialog() is None


def test_only_one_dialog_is_open_at_a_time() -> None:
    opened: list[str] = []
    is_open = threading.Event()
    may_close = threading.Event()
    closed = threading.Event()

    def show_blocking(title: str, _message: str) -> None:
        opened.append(title)
        is_open.set()
        # 사용자가 닫을 때까지 떠 있는 창을 흉내 냅니다.
        may_close.wait(5)
        closed.set()

    dialog = BackgroundDialog(show_blocking)

    # 창이 떠 있는 동안 온 알림은 새 창을 띄우지 않습니다.
    dialog.show("첫째", "글")
    assert is_open.wait(5)
    dialog.show("둘째", "글")
    may_close.set()
    assert closed.wait(5)

    # 닫은 뒤에는 다시 띄울 수 있습니다. 자물쇠를 놓을 때까지 잠깐 기다립니다.
    is_open.clear()
    for _ in range(200):
        dialog.show("셋째", "글")
        if is_open.wait(0.01):
            break
    assert opened == ["첫째", "셋째"]
