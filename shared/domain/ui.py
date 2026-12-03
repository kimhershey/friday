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
