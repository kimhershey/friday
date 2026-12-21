"""
@file test_speech_gate.py
@description 말 구간의 문(HST-WAKE-02)이 말의 시작과 끝을 흔들림 없이 정하는지 확인합니다.
@module agent.tests.test_speech_gate
"""

from agent.wake.speech_gate import GateChange, SpeechGate

_FRAME = 0.25


def _gate() -> SpeechGate:
    # 말소리 두 토막이면 시작, 조용한 세 토막이면 끝.
    return SpeechGate(start_seconds=0.5, end_seconds=0.75)


def test_opens_after_speech_lasts_long_enough() -> None:
    gate = _gate()

    changes = [gate.update(True, _FRAME), gate.update(True, _FRAME), gate.update(True, _FRAME)]

    assert changes == [None, GateChange.OPENED, None]
    assert gate.is_open


def test_single_noisy_frame_does_not_open() -> None:
    gate = _gate()

    changes = [
        gate.update(True, _FRAME),
        gate.update(False, _FRAME),
        gate.update(True, _FRAME),
        gate.update(False, _FRAME),
    ]

    assert changes == [None, None, None, None]
    assert not gate.is_open


def test_closes_after_silence_lasts_long_enough() -> None:
    gate = _gate()
    gate.update(True, _FRAME)
    gate.update(True, _FRAME)

    changes = [gate.update(False, _FRAME) for _ in range(3)]

    assert changes == [None, None, GateChange.CLOSED]
    assert not gate.is_open


def test_short_pause_does_not_close() -> None:
    gate = _gate()
    gate.update(True, _FRAME)
    gate.update(True, _FRAME)

    changes = [
        gate.update(False, _FRAME),
        gate.update(False, _FRAME),
        gate.update(True, _FRAME),
        gate.update(False, _FRAME),
        gate.update(False, _FRAME),
    ]

    assert changes == [None, None, None, None, None]
    assert gate.is_open


def test_reset_makes_ongoing_speech_count_from_the_start() -> None:
    gate = _gate()
    gate.update(True, _FRAME)
    gate.update(True, _FRAME)

    gate.reset()

    assert not gate.is_open
    assert gate.update(True, _FRAME) is None
    assert gate.update(True, _FRAME) is GateChange.OPENED


def test_a_pause_that_did_not_close_it_is_reported_once() -> None:
    gate = _gate()
    gate.update(True, _FRAME)
    gate.update(True, _FRAME)

    gate.update(False, _FRAME)
    gate.update(False, _FRAME)
    nothing_yet = gate.take_passed_pause()
    gate.update(True, _FRAME)

    assert nothing_yet == 0.0
    assert gate.take_passed_pause() == 0.5
    assert gate.take_passed_pause() == 0.0


def test_the_closing_length_can_be_changed_while_running() -> None:
    gate = _gate()
    gate.update(True, _FRAME)
    gate.update(True, _FRAME)

    gate.set_end_seconds(1.0)
    changes = [gate.update(False, _FRAME) for _ in range(4)]

    assert gate.end_seconds == 1.0
    assert changes == [None, None, None, GateChange.CLOSED]
    # 닫힌 쉼은 지나간 쉼이 아닙니다.
    assert gate.take_passed_pause() == 0.0
