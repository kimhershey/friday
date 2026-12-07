"""
@file failure_tone.py
@description 소리(HST-AUD-04) — 음성을 만들지 못했을 때 내는 안내음(VR-18)의 소리 토막을 만드는 계산입니다.
@module agent.audio.failure_tone

백엔드가 음성 합성을 두 번 해도 만들지 못하면, 말 대신 이 짧은 소리를 내어 답이 화면에 있음을 알립니다.
호출 응답음(낮은 음에서 높은 음으로)과 헷갈리지 않게 높은 음에서 낮은 음으로 두 번 울립니다.
"""

from agent.audio.wake_tone import Tone, build_tone

# 차례로 내는 음의 높이(Hz)와 길이(초).
_NOTES = ((494.0, 0.12), (370.0, 0.2))


def build_failure_tone(volume: float) -> Tone | None:
    """
    음성을 만들지 못했을 때의 안내음을 만듭니다.

    @param volume: 소리 크기(0~1). 0이면 안내음을 내지 않습니다.
    @returns: 안내음. 내지 않기로 했으면 None
    """
    if volume <= 0:
        return None
    return build_tone(_NOTES, volume)
