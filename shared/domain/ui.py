"""
@file ui.py
@description 도메인 값 — 화면에서 고르는 테마(UI-20)와 움직임 줄이기입니다.
@module shared.domain.ui
"""

from enum import StrEnum


class ThemeChoice(StrEnum):
    """
    설정 창에서 고르는 테마.

    DARK는 어두운 주황(기본), LIGHT는 밝은 파랑, OS는 운영체제의 밝기 설정을 따릅니다.
    """

    DARK = "dark"
    LIGHT = "light"
    OS = "os"


class MotionChoice(StrEnum):
    """
    설정 창에서 고르는 움직임 줄이기.

    OS는 운영체제의 설정을 따르고(기본), REDUCED는 늘 줄이고, FULL은 늘 그대로 보입니다.
    """

    OS = "os"
    REDUCED = "reduced"
    FULL = "full"


# 막의 투명도(퍼센트)로 고를 수 있는 범위(UI-12). 100이면 막이 보이지 않습니다.
VEIL_TRANSPARENCY_MIN = 50
VEIL_TRANSPARENCY_MAX = 100
# 고른 적이 없을 때의 막의 투명도(UI-10, 시안 WSettings): 최소화·음성 모드와 최대화 모드.
DEFAULT_MINIMIZED_VEIL = 80
DEFAULT_MAXIMIZED_VEIL = 86

# 판의 바탕 진하기(퍼센트)로 고를 수 있는 범위(UX-01). 100이면 뒤가 비치지 않습니다.
# 고른 적이 없으면 테마가 정한 값(어두운 테마 92, 밝은 테마 86)을 따릅니다.
PANEL_OPACITY_MIN = 40
PANEL_OPACITY_MAX = 100
