"""
@file display.py
@description 화면 표시의 낱말 — 프라이데이 화면의 두 가지 모드(UI-13)와 주 화면 위에 여는 기능 창(UI-17)입니다.
@module shared.domain.display
"""

from enum import StrEnum


class ScreenMode(StrEnum):
    """프라이데이 화면의 모드."""

    # 최소화·음성 모드: 호출된 동안에만 검은 막과 가운데 마크를 띄웁니다.
    MINIMIZED = "minimized"
    # 최대화 모드: 주 화면(판과 기능 창)을 띄웁니다.
    MAXIMIZED = "maximized"


class FeatureWindow(StrEnum):
    """
    주 화면 위에 여는 기능 창(UI-17). 열 수 있는 창이 생길 때 더합니다.

    값은 웹의 창 이름(features/hud/types/windows.ts)과 짝을 이룹니다.
    """

    MODELS = "models"
    MEMORY = "memory"
    APPROVALS = "approvals"
    JOBS = "jobs"
    ACTIVITY = "activity"
    TOOLS = "tools"
    SCHEDULES = "schedules"
    TRAINING_DATA = "training_data"
    SETTINGS = "settings"
