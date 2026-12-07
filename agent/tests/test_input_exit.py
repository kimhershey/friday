"""
@file test_input_exit.py
@description 입력 출구(HST-CTL-07, PRE-01, PRE-03)의 테스트 — 한 번에 한 주체만 입력을 내고, 눌린 것은 놓고 나옵니다.
@module agent.tests.test_input_exit
"""

import pytest

from agent.control.input_exit import (
    ACTOR_SCREEN_CONTROL,
    ACTOR_TEXT_ENTRY,
    HOLDER_EMERGENCY_STOP,
    InputBusyError,
    InputExit,
)
from agent.tests.input_fakes import FakeInputDevice
from agent.tests.text_fakes import FakeTextDevice
from shared.protocol.host_input import PointerButton


def _holder(exit_: InputExit) -> str | None:
    """지금 출구를 잡은 주체를 읽습니다(타입 검사가 앞의 값으로 좁히지 않게 따로 둠)."""
    return exit_.holder


def test_inputs_go_out_as_basic_steps() -> None:
    """입력은 이동, 누름, 놓음, 휠, 키 누름, 키 놓음으로 나뉘어 나갑니다(PRE-01)."""
    device = FakeInputDevice()
    exit_ = InputExit(device=device)

    with exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.move(10, 20)
        hold.press(PointerButton.LEFT)
        hold.release(PointerButton.LEFT)
        hold.wheel(-3)
        hold.key_down("ctrl")
        hold.key_up("ctrl")

    assert device.events == [
        ("move", 10, 20),
        ("press", "left"),
        ("release", "left"),
        ("wheel", -3),
        ("key_down", "ctrl"),
        ("key_up", "ctrl"),
    ]


def test_only_one_actor_holds_the_exit_at_a_time() -> None:
    """한 주체가 잡고 있는 동안 다른 주체는 입력을 내지 못합니다(PRE-03)."""
    exit_ = InputExit(device=FakeInputDevice())

    with exit_.hold(ACTOR_SCREEN_CONTROL):
        assert _holder(exit_) == ACTOR_SCREEN_CONTROL
        with pytest.raises(InputBusyError) as caught, exit_.hold(ACTOR_TEXT_ENTRY):
            pass
        assert caught.value.holder == ACTOR_SCREEN_CONTROL
        # 못 잡은 쪽이 물러나도 잡고 있던 쪽은 그대로입니다.
        assert _holder(exit_) == ACTOR_SCREEN_CONTROL

    assert _holder(exit_) is None
    with exit_.hold(ACTOR_TEXT_ENTRY):
        assert _holder(exit_) == ACTOR_TEXT_ENTRY


def test_unknown_actor_cannot_hold_the_exit() -> None:
    exit_ = InputExit(device=FakeInputDevice())

    with pytest.raises(ValueError, match="등록되지 않은"), exit_.hold("somebody"):
        pass
    assert exit_.holder is None


def test_pressed_inputs_are_released_when_the_work_fails_midway() -> None:
    """누른 채로 실패해도 버튼과 키를 놓고 나옵니다. 키는 누른 순서의 거꾸로 놓습니다."""
    device = FakeInputDevice()
    exit_ = InputExit(device=device)

    with pytest.raises(RuntimeError), exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.key_down("ctrl")
        hold.key_down("shift")
        hold.press(PointerButton.LEFT)
        raise RuntimeError("도중에 실패")

    assert device.events[3:] == [
        ("key_up", "shift"),
        ("key_up", "ctrl"),
        ("release", "left"),
    ]
    assert exit_.holder is None
    assert exit_.keys_down == []
    assert exit_.buttons_down == set()


def test_released_inputs_are_not_released_again() -> None:
    device = FakeInputDevice()
    exit_ = InputExit(device=device)

    with exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.key_down("alt")
        hold.key_up("alt")
        hold.press(PointerButton.RIGHT)
        hold.release(PointerButton.RIGHT)

    assert device.events == [
        ("key_down", "alt"),
        ("key_up", "alt"),
        ("press", "right"),
        ("release", "right"),
    ]


def test_emergency_stop_releases_everything_that_is_down() -> None:
    """긴급 정지는 출구를 잡은 주체가 있어도 눌린 버튼과 키를 모두 놓습니다(PRE-03)."""
    device = FakeInputDevice()
    exit_ = InputExit(device=device)

    with exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.key_down("ctrl")
        hold.press(PointerButton.LEFT)
        exit_.release_all()
        assert device.events[2:] == [("key_up", "ctrl"), ("release", "left")]

    # 나올 때 다시 놓지 않습니다.
    assert len(device.events) == 4


def test_release_goes_on_when_one_release_fails() -> None:
    device = FakeInputDevice()
    exit_ = InputExit(device=device)

    with exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.key_down("ctrl")
        hold.press(PointerButton.LEFT)
        device.failures["key_up"] = OSError("막힘")

    assert device.events[-1] == ("release", "left")
    assert exit_.keys_down == []


def test_press_that_fails_is_not_remembered() -> None:
    device = FakeInputDevice()
    device.failures["press"] = OSError("막힘")
    exit_ = InputExit(device=device)

    with pytest.raises(OSError, match="막힘"), exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.press(PointerButton.LEFT)

    assert device.events == []


def test_text_goes_out_through_the_exit() -> None:
    typist = FakeTextDevice()
    exit_ = InputExit(typist=typist)

    with exit_.hold(ACTOR_TEXT_ENTRY) as hold:
        hold.type_text("안녕하세요")

    assert typist.typed == ["안녕하세요"]


def test_missing_device_is_reported_as_an_os_error() -> None:
    """이 운영체제에 구현이 없으면 입력을 내지 못한다고 알립니다."""
    exit_ = InputExit()

    with exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        with pytest.raises(OSError, match="마우스와 키 입력"):
            hold.move(1, 1)
        with pytest.raises(OSError, match="글을 적을 수 없습니다"):
            hold.type_text("글")


def test_emergency_block_refuses_input_until_it_expires() -> None:
    now = [100.0]
    device = FakeInputDevice()
    exit_ = InputExit(device=device, clock=lambda: now[0])

    exit_.block(5.0)
    with pytest.raises(InputBusyError) as refused, exit_.hold(ACTOR_SCREEN_CONTROL):
        pass
    assert refused.value.holder == HOLDER_EMERGENCY_STOP

    # 시간이 지나면 다시 받습니다.
    now[0] = 105.0
    with exit_.hold(ACTOR_SCREEN_CONTROL) as hold:
        hold.move(1, 2)
    assert exit_.holder is None
