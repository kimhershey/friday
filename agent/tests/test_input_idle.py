"""
@file test_input_idle.py
@description 사용자가 PC를 쓰지 않은 시간을 알려 주는 명령(input.idle)을 가짜 운영체제로 확인합니다(PW-04).
@module agent.tests.test_input_idle
"""

import sys

import pytest

from agent.control.input_idle import InputIdle
from agent.control.ports import ControlError
from agent.control.windows_input_idle import build_idle_probe, idle_milliseconds
from shared.protocol.host_control import ControlErrorCode, NoArguments


class _Probe:
    """정해 둔 값을 내주는 가짜 운영체제."""

    def __init__(self, seconds: float = 0.0, failure: OSError | None = None) -> None:
        self.seconds = seconds
        self.failure = failure

    def idle_seconds(self) -> float:
        if self.failure is not None:
            raise self.failure
        return self.seconds


async def test_the_idle_time_is_passed_on() -> None:
    data = await InputIdle(_Probe(seconds=421.5)).read(NoArguments())

    assert data.idle_seconds == 421.5


async def test_a_value_below_zero_is_read_as_just_used() -> None:
    data = await InputIdle(_Probe(seconds=-0.2)).read(NoArguments())

    assert data.idle_seconds == 0


async def test_a_failure_of_the_system_is_reported() -> None:
    idle = InputIdle(_Probe(failure=OSError(5, "액세스가 거부되었습니다")))

    with pytest.raises(ControlError) as caught:
        await idle.read(NoArguments())

    assert caught.value.code is ControlErrorCode.FAILED
    assert "액세스가 거부되었습니다" in caught.value.detail


def test_idle_time_is_counted_across_the_wrap_of_the_tick_count() -> None:
    assert idle_milliseconds(10_000, 4_000) == 6_000
    # 켜진 지 49.7일이 지나 센 값이 0으로 돌아간 직후.
    assert idle_milliseconds(500, (1 << 32) - 1_500) == 2_000
    assert idle_milliseconds(7, 7) == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Windows에서는 실제 구현을 내줍니다.")
def test_other_systems_do_not_take_the_command() -> None:
    assert build_idle_probe() is None
