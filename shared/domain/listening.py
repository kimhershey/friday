"""
@file listening.py
@description 도메인 모델(CMN-DOMAIN) — 설정 창에서 바꾸는 듣기 설정(UI-06)의 낱말과 계산입니다. 호출어 감도와, 대답한 뒤 이어서 듣는 시간입니다.
@module shared.domain.listening

호출어는 말소리 감지 모델이 "말소리"라고 본 소리만 받아 적어 가립니다. 감도는 그 문턱(말소리일 확률)을
옮깁니다. 높이면 작은 목소리도 듣지만 주변 소리에도 더 자주 반응합니다. 설정 창에서는 문턱을 숫자로
고르고, 세 단계의 감도는 미리 정한 문턱으로 남습니다.

받아 적은 글이 호출어와 얼마나 비슷해야 하는지(호출어 일치)도 고릅니다. 엄격은 정해 둔 꼴과 똑같아야
하고, 보통과 너그러움은 자모가 하나나 둘 다르게 받아 적은 것도 받아들입니다.

호출어를 받아 적는 모델은 처음 켤 때 내려받아 읽습니다. 그동안에는 불러도 알아듣지 못하므로,
준비가 됐는지(호출어 준비)를 화면에 알립니다.
"""

from enum import StrEnum


class WakeSensitivity(StrEnum):
    """호출어 감도의 단계."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class WakeReadiness(StrEnum):
    """
    호출어를 알아들을 준비가 됐는지.

    PREPARING은 호출어를 받아 적는 모델을 내려받거나 읽는 중, READY는 부르면 알아듣는 상태,
    FAILED는 모델을 읽지 못해 알아듣지 못하는 상태입니다.
    """

    PREPARING = "preparing"
    READY = "ready"
    FAILED = "failed"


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

# 설정 창에서 고를 수 있는 말소리 문턱의 범위. 너무 낮으면 잡음마다, 너무 높으면 큰 소리에만 반응합니다.
SPEECH_THRESHOLD_MIN = 0.2
SPEECH_THRESHOLD_MAX = 0.8


class WakeMatch(StrEnum):
    """받아 적은 글이 호출어와 얼마나 비슷해야 받아들일지."""

    STRICT = "strict"
    NORMAL = "normal"
    LENIENT = "lenient"


# 단계마다 받아들이는 비슷한 정도(자모 단위, 0~1). "프라이데이"는 자모가 10개라 0.9는 하나, 0.8은 둘까지 다릅니다.
_MATCH_SIMILARITY = {
    WakeMatch.STRICT: 1.0,
    WakeMatch.NORMAL: 0.9,
    WakeMatch.LENIENT: 0.8,
}


def match_similarity(match: WakeMatch) -> float:
    """
    호출어 일치 단계의 문턱(비슷한 정도)을 돌려줍니다.

    @param match: 고른 단계
    @returns: 0~1. 1이면 정해 둔 꼴과 똑같아야 합니다.
    """
    return _MATCH_SIMILARITY[match]


def preset_of(base: float, threshold: float) -> WakeSensitivity | None:
    """
    문턱이 세 단계의 감도 가운데 하나와 같으면 그 감도를 돌려줍니다.

    @param base: 보통 감도일 때의 문턱
    @param threshold: 지금의 문턱
    @returns: 같은 감도. 숫자로 따로 골랐으면 None
    """
    for sensitivity in WakeSensitivity:
        if abs(speech_threshold(base, sensitivity) - threshold) < 1e-6:
            return sensitivity
    return None


def speech_threshold(base: float, sensitivity: WakeSensitivity) -> float:
    """
    감도에 맞는 말소리 감지의 문턱을 셉니다.

    @param base: 보통 감도일 때의 문턱(환경변수 FRIDAY_AGENT_WAKE_VAD_THRESHOLD)
    @param sensitivity: 고른 감도
    @returns: 문턱(0.05~0.95). 확률이 이 값 이상인 소리를 말소리로 봅니다.
    """
    shifted = base + _THRESHOLD_SHIFT[sensitivity]
    return round(min(_THRESHOLD_MAX, max(_THRESHOLD_MIN, shifted)), 4)
