"""
@file test_windows_text_reader.py
@description Windows 글자 인식이 적은 줄을 글자 줄로 옮기는지 확인합니다.
@module agent.tests.test_windows_text_reader
"""

from agent.screen.ports import TextLine
from agent.screen.windows_text_reader import parse_lines
from shared.protocol.host_control import ScreenRect


def test_rows_become_lines_with_their_place() -> None:
    output = "\ufeff130\t73\t48\t28\t친구\r\n207\t499\t120\t22\t오늘 12월 17일\r\n"

    assert parse_lines(output) == [
        TextLine(text="친구", rect=ScreenRect(left=130, top=73, width=48, height=28)),
        TextLine(text="오늘 12월 17일", rect=ScreenRect(left=207, top=499, width=120, height=22)),
    ]


def test_a_tab_in_the_text_stays_in_the_text() -> None:
    assert parse_lines("1\t2\t3\t4\t이름\t별명") == [
        TextLine(text="이름\t별명", rect=ScreenRect(left=1, top=2, width=3, height=4))
    ]


def test_rows_of_a_wrong_shape_are_passed_over() -> None:
    output = "\n".join(
        [
            "경고: 무엇인가",
            "1\t2\t3\t글자",
            "가\t2\t3\t4\t글자",
            "1\t2\t0\t4\t너비 없음",
            "-5\t2\t3\t4\t그림 밖",
            "1\t2\t3\t4\t   ",
            "10\t20\t30\t40\t남음",
        ]
    )

    assert [line.text for line in parse_lines(output)] == ["남음"]
