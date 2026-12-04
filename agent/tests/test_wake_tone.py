"""
@file test_wake_tone.py
@description 호출 응답음(VR-03)의 소리 토막이 정한 크기와 길이로 만들어지는지 확인합니다.
@module agent.tests.test_wake_tone
"""

import array

from agent.audio.wake_tone import WAKE_TONE_SAMPLE_RATE, build_wake_tone


def test_the_tone_is_short_and_no_louder_than_asked() -> None:
    tone = build_wake_tone(0.3)

    assert tone is not None
    samples = array.array("h")
    samples.frombytes(tone.audio)
    assert tone.sample_rate == WAKE_TONE_SAMPLE_RATE
    # 말을 가리지 않게 0.2초를 넘지 않습니다.
    assert 0.1 < len(samples) / tone.sample_rate < 0.2
    assert 0.25 * 32767 < max(samples) <= 0.3 * 32767
    # 딱 끊기는 소리가 나지 않게 처음과 끝은 조용합니다.
    assert samples[0] == 0
    assert abs(samples[-1]) < 400


def test_zero_volume_means_no_tone() -> None:
    assert build_wake_tone(0.0) is None
