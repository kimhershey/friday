"""
@file test_windows_power_controller.py
@description Windows 전원 구현(HST-CTL-05)에서 운영체제 없이 확인할 수 있는 부분을 확인합니다(PW-01, PW-06).
@module agent.tests.test_windows_power_controller

실제 잠금, 절전, 종료는 Windows PC에서 따로 확인합니다.
"""

import sys

import pytest

from agent.control.windows_power_controller import build_power_controller, shutdown_arguments
from shared.protocol.host_control import PowerAction


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (PowerAction.SHUTDOWN, ("/s", "/t", "0")),
        (PowerAction.RESTART, ("/r", "/t", "0")),
    ],
)
def test_shutdown_command_arguments(action: PowerAction, expected: tuple[str, ...]) -> None:
    assert shutdown_arguments(action) == expected


@pytest.mark.parametrize("action", [PowerAction.SHUTDOWN, PowerAction.RESTART])
def test_programs_are_never_forced_to_close(action: PowerAction) -> None:
    # 강제로 닫으면 저장하지 않은 작업을 묻지 않고 잃습니다(PW-06).
    lowered = [argument.lower() for argument in shutdown_arguments(action)]

    assert "/f" not in lowered
    assert "-f" not in lowered


@pytest.mark.parametrize("action", [PowerAction.LOCK, PowerAction.SLEEP, PowerAction.HIBERNATE])
def test_other_actions_do_not_use_the_shutdown_command(action: PowerAction) -> None:
    with pytest.raises(ValueError, match="shutdown 명령으로 하지 않는 동작"):
        shutdown_arguments(action)


def test_power_control_is_only_built_on_windows() -> None:
    controller = build_power_controller()

    assert (controller is not None) == (sys.platform == "win32")
