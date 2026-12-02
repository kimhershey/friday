"""
@file test_windows_text_controller.py
@description Windows 글 입력 구현(HST-CTL-07)에서 운영체제 없이 확인할 수 있는 부분을 확인합니다(PC-09).
@module agent.tests.test_windows_text_controller

실제 키보드 입력과 클립보드는 Windows PC에서 따로 확인합니다.
"""

import sys

from agent.control.windows_text_controller import (
    Stroke,
    StrokeKind,
    build_text_controller,
    typing_plan,
)


def test_korean_letters_become_one_stroke_each() -> None:
    plan = typing_plan("가나")

    assert plan == [Stroke(StrokeKind.UNIT, 0xAC00), Stroke(StrokeKind.UNIT, 0xB098)]


def test_line_break_is_its_own_stroke_and_not_a_letter() -> None:
    plan = typing_plan("a\nb")

    assert plan == [
        Stroke(StrokeKind.UNIT, ord("a")),
        Stroke(StrokeKind.LINE_BREAK),
        Stroke(StrokeKind.UNIT, ord("b")),
    ]


def test_letters_outside_the_basic_plane_are_split_in_two() -> None:
    # 그림 문자는 UTF-16 단위 둘로 넣어야 한 글자로 들어갑니다.
    plan = typing_plan("😀")

    assert plan == [Stroke(StrokeKind.UNIT, 0xD83D), Stroke(StrokeKind.UNIT, 0xDE00)]


def test_empty_text_has_no_strokes() -> None:
    assert typing_plan("") == []


def test_text_control_is_only_built_on_windows() -> None:
    controller = build_text_controller()

    assert (controller is not None) == (sys.platform == "win32")
