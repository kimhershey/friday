"""
@file ui.py
@description 도메인 값 — 화면에서 고르는 테마입니다(UI-20).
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
