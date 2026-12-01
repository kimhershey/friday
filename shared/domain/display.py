"""
@file display.py
@description 화면 표시의 낱말 — 프라이데이 화면의 두 가지 모드입니다(UI-13).
@module shared.domain.display
"""

from enum import StrEnum


class ScreenMode(StrEnum):
    """프라이데이 화면의 모드."""

    # 최소화·음성 모드: 호출된 동안에만 검은 막과 가운데 마크를 띄웁니다.
    MINIMIZED = "minimized"
    # 최대화 모드: 주 화면(판과 기능 창)을 띄웁니다.
    MAXIMIZED = "maximized"
