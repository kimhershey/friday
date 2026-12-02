"""
@file test_windows_settings_controller.py
@description Windows 쪽 시스템 설정 구현(HST-CTL-04) 가운데 운영체제 없이 볼 수 있는 부분(출력 읽기, 구문 만들기, 밝기 값 옮기기)을 확인합니다(PC-03).
@module agent.tests.test_windows_settings_controller

실제 장치를 다루는 부분은 Windows에서만 돌아, 여기서는 확인하지 못합니다.
"""

import sys

import pytest

from agent.control.ports import RadioKind
from agent.control.windows_powershell import run_powershell
from agent.control.windows_settings_controller import (
    brightness_set_script,
    build_settings_controller,
    from_percent,
    parse_level,
    parse_radio_states,
    radio_set_script,
    to_percent,
)


def test_radio_states_are_read_by_kind() -> None:
    output = (
        '[{"Kind":"WiFi","State":"On"},{"Kind":"Bluetooth","State":"Off"},'
        '{"Kind":"MobileBroadband","State":"On"}]'
    )

    assert parse_radio_states(output) == {RadioKind.WIFI: True, RadioKind.BLUETOOTH: False}


def test_single_radio_and_unusable_radios_are_handled() -> None:
    # 항목이 하나면 PowerShell이 배열이 아니라 객체로 낼 수 있습니다.
    assert parse_radio_states('﻿{"Kind":"Bluetooth","State":"On"}\r\n') == {
        RadioKind.BLUETOOTH: True
    }
    # 켤 수도 끌 수도 없는 장치는 없는 것으로 봅니다.
    assert parse_radio_states('[{"Kind":"WiFi","State":"Disabled"}]') == {}
    # 같은 종류가 둘이면 하나라도 켜져 있으면 켜진 것입니다.
    assert parse_radio_states('[{"Kind":"WiFi","State":"Off"},{"Kind":"WiFi","State":"On"}]') == {
        RadioKind.WIFI: True
    }


@pytest.mark.parametrize("output", ["", "   ", "오류", "[1, 2]", '{"Kind": 3}', "null"])
def test_broken_radio_output_means_no_radios(output: str) -> None:
    assert parse_radio_states(output) == {}


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("70\r\n", 70),
        ("0", 0),
        ("100", 100),
        ("", None),
        ("101", None),
        ("-3", None),
        ("7.5", None),
    ],
)
def test_level_output_is_read_only_inside_its_range(output: str, expected: int | None) -> None:
    assert parse_level(output) == expected


@pytest.mark.parametrize(
    ("kind", "on", "name", "state"),
    [
        (RadioKind.WIFI, False, "WiFi", "Off"),
        (RadioKind.BLUETOOTH, True, "Bluetooth", "On"),
    ],
)
def test_radio_script_names_the_radio_and_the_state(
    kind: RadioKind, on: bool, name: str, state: str
) -> None:
    script = radio_set_script(kind, on)

    assert f"$_.Kind.ToString() -eq '{name}'" in script
    assert f"SetStateAsync('{state}')" in script
    # 틀의 겹친 중괄호가 하나로 풀렸고, 준비 구문의 중괄호는 그대로입니다.
    assert "{{" not in script
    assert "}}" not in script
    assert "function Await($operation, $resultType) {" in script
    assert script.count("{") == script.count("}")


def test_brightness_script_keeps_the_level_in_range() -> None:
    assert "Brightness = [byte]40 }" in brightness_set_script(40)
    assert "Brightness = [byte]100 }" in brightness_set_script(250)
    assert "Brightness = [byte]0 }" in brightness_set_script(-5)
    assert "{{" not in brightness_set_script(40)


@pytest.mark.parametrize(
    ("current", "low", "high", "percent"),
    [(50, 0, 100, 50), (0, 0, 100, 0), (128, 0, 255, 50), (30, 20, 70, 20), (90, 20, 70, 100)],
)
def test_monitor_values_are_carried_to_percent(
    current: int, low: int, high: int, percent: int
) -> None:
    assert to_percent(current, low, high) == percent


@pytest.mark.parametrize(
    ("level", "low", "high", "value"),
    [(50, 0, 100, 50), (100, 0, 255, 255), (50, 20, 70, 45), (0, 20, 70, 20), (140, 0, 100, 100)],
)
def test_percent_is_carried_to_monitor_values(level: int, low: int, high: int, value: int) -> None:
    assert from_percent(level, low, high) == value


def test_monitor_without_a_range_is_handled() -> None:
    assert to_percent(5, 10, 10) == 0
    assert from_percent(60, 10, 10) == 10


@pytest.mark.skipif(sys.platform == "win32", reason="Windows에는 구현이 있습니다.")
def test_other_systems_have_no_settings_controller_and_no_powershell() -> None:
    assert build_settings_controller() is None
    with pytest.raises(OSError, match="Windows에서만"):
        run_powershell("Get-Date", seconds=1.0)
