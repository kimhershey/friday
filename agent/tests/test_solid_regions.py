"""
@file test_solid_regions.py
@description 프라이데이 화면에서 입력을 받는 자리를 읽고, 마우스의 자리로 입력을 받을지 가리는 계산의 시험입니다(UI-15).
@module agent.tests.test_solid_regions
"""

import pytest

from agent.status.solid_regions import (
    MAX_SOLID_RECTS,
    SOLID_MARGIN_PIXELS,
    GateBoard,
    InputGate,
    SolidRect,
    parse_solid_report,
)


class _Clock:
    """손으로 돌리는 시계."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_parse_scales_css_pixels_to_device_pixels() -> None:
    rects = parse_solid_report({"scale": 1.5, "rects": [[24, 84, 250, 120]]})

    assert rects == (
        SolidRect(
            left=36 - SOLID_MARGIN_PIXELS,
            top=126 - SOLID_MARGIN_PIXELS,
            right=411 + SOLID_MARGIN_PIXELS,
            bottom=306 + SOLID_MARGIN_PIXELS,
        ),
    )


def test_parse_rounds_outward() -> None:
    rects = parse_solid_report({"scale": 1.25, "rects": [[0.5, 0.5, 10.1, 10.1]]})

    assert rects is not None
    # 0.625 → 0, 13.25 → 14: 걸친 화소까지 자리에 넣습니다.
    assert rects[0].left == 0 - SOLID_MARGIN_PIXELS
    assert rects[0].right == 14 + SOLID_MARGIN_PIXELS


def test_parse_accepts_empty_list() -> None:
    assert parse_solid_report({"scale": 1, "rects": []}) == ()


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "rects",
        [],
        {},
        {"rects": []},
        {"scale": "1", "rects": []},
        {"scale": True, "rects": []},
        {"scale": 0, "rects": []},
        {"scale": 100, "rects": []},
        {"scale": float("nan"), "rects": []},
        {"scale": 1, "rects": None},
        {"scale": 1, "rects": [[0, 0, 10]]},
        {"scale": 1, "rects": [[0, 0, 10, "10"]]},
        {"scale": 1, "rects": [[0, 0, 0, 10]]},
        {"scale": 1, "rects": [[0, 0, 10, -1]]},
        {"scale": 1, "rects": [[0, 0, float("inf"), 10]]},
        {"scale": 1, "rects": [[0, 0, 10, 10], "x"]},
        {"scale": 1, "rects": [[0, 0, 1e9, 10]]},
        {"scale": 1, "rects": [[0, 0, 1, 1]] * (MAX_SOLID_RECTS + 1)},
    ],
)
def test_parse_rejects_malformed_report(payload: object) -> None:
    assert parse_solid_report(payload) is None


def test_gate_takes_all_input_before_any_report() -> None:
    gate = InputGate(clock=_Clock())

    assert gate.decide(900, 500, is_button_down=False) is True


def test_gate_passes_input_outside_reported_rects() -> None:
    gate = InputGate(clock=_Clock())
    gate.report((SolidRect(left=0, top=0, right=100, bottom=100),))

    assert gate.decide(50, 50, is_button_down=False) is True
    assert gate.decide(99, 99, is_button_down=False) is True
    assert gate.decide(100, 50, is_button_down=False) is False
    assert gate.decide(500, 500, is_button_down=False) is False


def test_gate_passes_everything_when_nothing_is_solid() -> None:
    gate = InputGate(clock=_Clock())
    gate.report(())

    assert gate.decide(10, 10, is_button_down=False) is False


def test_gate_keeps_answer_while_button_is_down() -> None:
    gate = InputGate(clock=_Clock())
    gate.report((SolidRect(left=0, top=0, right=100, bottom=100),))

    # 판 위에서 누른 채 밖으로 끌어도 놓을 때까지는 입력을 받습니다.
    assert gate.decide(50, 50, is_button_down=False) is True
    assert gate.decide(500, 500, is_button_down=True) is True
    assert gate.decide(500, 500, is_button_down=False) is False
    # 밖에서 누른 채 판 위를 지나도 가로채지 않습니다.
    assert gate.decide(50, 50, is_button_down=True) is False
    assert gate.decide(50, 50, is_button_down=False) is True


def test_gate_takes_all_input_again_when_report_goes_stale() -> None:
    clock = _Clock()
    gate = InputGate(lifetime_seconds=5.0, clock=clock)
    gate.report((SolidRect(left=0, top=0, right=100, bottom=100),))
    assert gate.decide(500, 500, is_button_down=False) is False

    # 화면이 멈춰 다시 알리지 않으면 창 전체가 입력을 받습니다.
    clock.now += 5.1
    assert gate.decide(500, 500, is_button_down=False) is True

    # 다시 알리면 그 자리를 따릅니다.
    gate.report((SolidRect(left=0, top=0, right=100, bottom=100),))
    assert gate.decide(500, 500, is_button_down=False) is False


def _board_with_screen() -> tuple[GateBoard, InputGate]:
    """왼쪽 위가 (1920, 0)인 창 하나를 띄워 둔 모음과 그 창의 입력 가림."""
    board = GateBoard()
    gate = InputGate(clock=_Clock())
    board.add("screen", gate)
    board.set_place("screen", 1920, 0)
    board.set_visible("screen", True)
    return board, gate


def test_board_reports_only_changes() -> None:
    board, gate = _board_with_screen()
    gate.report((SolidRect(left=0, top=0, right=100, bottom=100),))

    # 창은 입력을 받는 채로 시작하므로, 판 위에 있으면 바꿀 것이 없습니다.
    assert board.sweep(1930, 10, is_button_down=False) == []
    # 판 밖으로 나가면 넘기게 하고, 그대로 있으면 다시 알리지 않습니다.
    assert board.sweep(2500, 500, is_button_down=False) == [("screen", False)]
    assert board.sweep(2501, 500, is_button_down=False) == []
    # 판 위로 돌아오면 다시 받게 합니다.
    assert board.sweep(1930, 10, is_button_down=False) == [("screen", True)]


def test_board_measures_from_window_origin() -> None:
    board, gate = _board_with_screen()
    gate.report((SolidRect(left=0, top=0, right=100, bottom=100),))

    # 화면 전체에서 (10, 10)은 이 창의 왼쪽 밖입니다.
    assert board.sweep(10, 10, is_button_down=False) == [("screen", False)]

    # 창을 옮기면 옮긴 자리에서 잽니다.
    board.set_place("screen", 0, 0)
    assert board.sweep(10, 10, is_button_down=False) == [("screen", True)]


def test_board_skips_hidden_and_removed_windows() -> None:
    board, gate = _board_with_screen()
    gate.report(())

    board.set_visible("screen", False)
    assert board.sweep(2500, 500, is_button_down=False) == []

    board.set_visible("screen", True)
    assert board.sweep(2500, 500, is_button_down=False) == [("screen", False)]

    board.remove("screen")
    assert board.sweep(1930, 10, is_button_down=False) == []
    # 모르는 창을 옮기거나 띄워도 문제가 없습니다.
    board.set_place("screen", 0, 0)
    board.set_visible("screen", True)
