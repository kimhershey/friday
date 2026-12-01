"""
@file test_windows_app_controller.py
@description Windows의 프로그램 구현(HST-CTL-02) 가운데 운영체제 없이 볼 수 있는 부분을 확인합니다: 설치 목록의 해석과 운영체제별 선택.
@module agent.tests.test_windows_app_controller

창을 다루는 부분은 Windows에서만 돌 수 있어 여기서는 확인하지 못합니다.
"""

import sys

from agent.control.ports import InstalledApp
from agent.control.windows_app_controller import build_app_controller, parse_start_apps


def test_start_menu_list_is_read_from_json() -> None:
    output = (
        '﻿[{"Name":"Google Chrome","AppID":"Chrome"},'
        '{"Name":" 계산기 ","AppID":"Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"},'
        '{"Name":"","AppID":"x"},{"Name":"이름만"},"글"]'
    )

    assert parse_start_apps(output) == [
        InstalledApp("Google Chrome", "Chrome"),
        InstalledApp("계산기", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
    ]


def test_single_entry_and_empty_or_broken_output_are_handled() -> None:
    assert parse_start_apps('{"Name":"메모장","AppID":"notepad"}') == [
        InstalledApp("메모장", "notepad")
    ]
    assert parse_start_apps("") == []
    assert parse_start_apps("Get-StartApps : 오류") == []


def test_program_control_is_only_built_on_windows() -> None:
    controller = build_app_controller()

    assert (controller is not None) == (sys.platform == "win32")
