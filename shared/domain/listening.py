"""
@file listening.py
@description 도메인 모델(CMN-DOMAIN) — 설정 창에서 바꾸는 듣기 설정(UI-06)의 낱말과 계산입니다. 호출어 감도와, 대답한 뒤 이어서 듣는 시간입니다.
@module shared.domain.listening

호출어는 말소리 감지 모델이 "말소리"라고 본 소리만 받아 적어 가립니다. 감도는 그 문턱(말소리일 확률)을
옮깁니다. 높이면 작은 목소리도 듣지만 주변 소리에도 더 자주 반응합니다.
"""

from enum import StrEnum


class WakeSensitivity(StrEnum):
    """호출어 감도의 단계."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


# 설정 창에서 고를 수 있는, 대답한 뒤 이어서 듣는 시간(초). 0은 이어서 듣지 않음입니다.
FOLLOW_UP_CHOICES: tuple[int, ...] = (0, 5, 8, 12)
# 이어서 듣는 시간의 한도(초). 환경변수(FRIDAY_AGENT_VOICE_FOLLOW_UP_SECONDS)의 한도와 같습니다.
FOLLOW_UP_MAX_SECONDS = 600.0

# 감도마다 말소리 감지의 문턱에 더하는 값. 문턱이 낮을수록 작은 소리도 말소리로 봅니다.
_THRESHOLD_SHIFT = {
    WakeSensitivity.LOW: 0.15,
    WakeSensitivity.NORMAL: 0.0,
    WakeSensitivity.HIGH: -0.15,
}
_THRESHOLD_MIN = 0.05
_THRESHOLD_MAX = 0.95


def speech_threshold(base: float, sensitivity: WakeSensitivity) -> float:
    """
    감도에 맞는 말소리 감지의 문턱을 셉니다.

    @param base: 보통 감도일 때의 문턱(환경변수 FRIDAY_AGENT_WAKE_VAD_THRESHOLD)
    @param sensitivity: 고른 감도
    @returns: 문턱(0.05~0.95). 확률이 이 값 이상인 소리를 말소리로 봅니다.
    """
    shifted = base + _THRESHOLD_SHIFT[sensitivity]
    return round(min(_THRESHOLD_MAX, max(_THRESHOLD_MIN, shifted)), 4)
