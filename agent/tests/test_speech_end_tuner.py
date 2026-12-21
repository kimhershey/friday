"""
@file test_speech_end_tuner.py
@description 말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮기는 계산(HST-WAKE-02)을 확인합니다.
@module agent.tests.test_speech_end_tuner
"""

import pytest

from agent.wake.speech_end_tuner import SpeechEndTuner


def _tuner(*, is_enabled: bool = True) -> SpeechEndTuner:
    return SpeechEndTuner(base_seconds=0.8, max_seconds=1.6, is_enabled=is_enabled)


def test_it_starts_at_the_configured_length() -> None:
    assert _tuner().seconds == 0.8
    assert _tuner(is_enabled=False).seconds == 0.8


def test_a_cut_utterance_makes_it_wait_longer() -> None:
    tuner = _tuner()

    tuner.note_cut(1.0)
    after_one = tuner.seconds
    tuner.note_cut(1.0)
    tuner.note_cut(1.0)

    # 한 번에 다 옮기지 않고, 거듭 끊기면 그 쉼을 넘깁니다.
    assert 0.8 < after_one < 1.0
    assert 1.0 < tuner.seconds <= 1.2


def test_it_never_waits_longer_than_the_limit() -> None:
    tuner = _tuner()

    for _ in range(50):
        tuner.note_cut(1.6)

    assert tuner.seconds == pytest.approx(1.6)


def test_a_pause_longer_than_the_limit_is_another_utterance() -> None:
    tuner = _tuner()

    tuner.note_cut(1.7)
    tuner.note_cut(0)
    tuner.note_cut(-0.1)

    assert tuner.seconds == 0.8


def test_short_pauses_while_speaking_bring_it_back_slowly() -> None:
    tuner = _tuner()
    for _ in range(5):
        tuner.note_cut(1.2)
    learned = tuner.seconds

    tuner.note_pause(0.5)
    after_one = tuner.seconds
    for _ in range(200):
        tuner.note_pause(0.5)

    assert learned > 1.2
    assert learned - 0.1 < after_one < learned
    # 정해 둔 길이 아래로는 내려가지 않습니다.
    assert tuner.seconds == pytest.approx(0.8)


def test_gaps_between_words_are_not_counted() -> None:
    tuner = _tuner()
    for _ in range(5):
        tuner.note_cut(1.2)
    learned = tuner.seconds

    tuner.note_pause(0.3)

    assert tuner.seconds == learned


def test_nothing_is_learned_while_it_is_off() -> None:
    tuner = _tuner(is_enabled=False)

    tuner.note_cut(1.2)
    tuner.note_pause(1.0)

    assert tuner.seconds == 0.8


def test_turning_it_off_forgets_what_was_learned() -> None:
    tuner = _tuner()
    tuner.note_cut(1.2)

    tuner.set_enabled(False)
    off = tuner.seconds
    tuner.set_enabled(True)

    assert (off, tuner.seconds) == (0.8, 0.8)


def test_a_limit_below_the_configured_length_means_no_change() -> None:
    tuner = SpeechEndTuner(base_seconds=0.8, max_seconds=0.5, is_enabled=True)

    tuner.note_cut(0.7)

    assert tuner.seconds == 0.8
