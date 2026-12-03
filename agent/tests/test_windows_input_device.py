"""
@file test_windows_input_device.py
@description Windows 입력 장치(HST-CTL-07)의 테스트 — 운영체제 없이 셀 수 있는 것(키 값, 절대 눈금)을 확인합니다.
@module agent.tests.test_windows_input_device
"""

import sys

import pytest

from agent.control.windows_input_device import (
    ABSOLUTE_MAX,
    absolute_position,
    build_input_device,
    is_extended,
    virtual_key,
)
from shared.protocol.host_control import ScreenRect
from shared.protocol.host_input import INPUT_KEYS

_ONE_MONITOR = ScreenRect(left=0, top=0, width=1920, height=1080)
# 주 모니터의 왼쪽에 모니터가 하나 더 있어 가로 자리가 음수부터 시작합니다.
_TWO_MONITORS = ScreenRect(left=-1920, top=0, width=3840, height=1080)


def test_every_input_key_has_a_virtual_key() -> None:
    """누를 수 있는 키는 모두 서로 다른 가상 키 값으로 옮겨집니다."""
    values = {key: virtual_key(key) for key in INPUT_KEYS}

    assert len(set(values.values())) == len(INPUT_KEYS)
    assert values["a"] == 0x41
    assert values["z"] == 0x5A
    assert values["0"] == 0x30
    assert values["9"] == 0x39
    assert values["f1"] == 0x70
    assert values["f12"] == 0x7B
    assert values["enter"] == 0x0D
    assert values["ctrl"] == 0x11


def test_unknown_key_has_no_virtual_key() -> None:
    with pytest.raises(ValueError, match="누를 수 없는 키"):
        virtual_key("win")


def test_arrow_and_edit_keys_are_extended() -> None:
    assert is_extended("left")
    assert is_extended("delete")
    assert is_extended("page_down")
    assert not is_extended("enter")
    assert not is_extended("a")


def test_absolute_position_spans_the_whole_desktop() -> None:
    assert absolute_position(0, 0, _ONE_MONITOR) == (0, 0)
    assert absolute_position(1919, 1079, _ONE_MONITOR) == (ABSOLUTE_MAX, ABSOLUTE_MAX)
    x, y = absolute_position(960, 540, _ONE_MONITOR)
    assert abs(x - ABSOLUTE_MAX // 2) < 40
    assert abs(y - ABSOLUTE_MAX // 2) < 40


def test_absolute_position_counts_from_the_left_most_monitor() -> None:
    assert absolute_position(-1920, 0, _TWO_MONITORS) == (0, 0)
    x, _ = absolute_position(0, 0, _TWO_MONITORS)
    assert abs(x - ABSOLUTE_MAX // 2) < 20


def test_absolute_position_refuses_a_point_off_the_desktop() -> None:
    with pytest.raises(ValueError, match="화면의 밖"):
        absolute_position(1920, 10, _ONE_MONITOR)
    with pytest.raises(ValueError, match="화면의 밖"):
        absolute_position(10, -1, _ONE_MONITOR)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows가 아닌 곳에서만 확인합니다.")
def test_no_input_device_off_windows() -> None:
    assert build_input_device() is None
