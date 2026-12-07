"""
@file test_listening.py
@description 듣기 설정의 계산(UI-06) — 호출어 감도가 말소리 감지의 문턱을 어떻게 옮기는지 확인합니다.
@module shared.tests.test_listening
"""

import pytest

from shared.domain.listening import FOLLOW_UP_CHOICES, WakeSensitivity, speech_threshold


def test_normal_sensitivity_keeps_the_configured_threshold() -> None:
    assert speech_threshold(0.5, WakeSensitivity.NORMAL) == 0.5


def test_higher_sensitivity_lowers_the_threshold_and_lower_raises_it() -> None:
    high = speech_threshold(0.5, WakeSensitivity.HIGH)
    low = speech_threshold(0.5, WakeSensitivity.LOW)

    assert high < 0.5 < low
    assert (high, low) == (0.35, 0.65)


@pytest.mark.parametrize(
    ("base", "sensitivity", "expected"),
    [
        (0.1, WakeSensitivity.HIGH, 0.05),
        (0.9, WakeSensitivity.LOW, 0.95),
    ],
)
def test_the_threshold_stays_a_probability(
    base: float, sensitivity: WakeSensitivity, expected: float
) -> None:
    assert speech_threshold(base, sensitivity) == expected


def test_follow_up_can_be_turned_off_and_keeps_the_default() -> None:
    # 0은 이어서 듣지 않음이고, 환경변수의 처음 값(8초)이 고를 수 있는 값에 들어 있습니다.
    assert 0 in FOLLOW_UP_CHOICES
    assert 8 in FOLLOW_UP_CHOICES
