"""
@file ui_settings.py
@description schema — 화면 설정(테마, 표시 언어, 움직임 줄이기)의 요청과 응답 모양입니다(UI-08, UI-20).
@module backend.app.schemas.ui_settings
"""

from pydantic import BaseModel, ConfigDict

from shared.config.settings import Locale
from shared.domain.ui import MotionChoice, ThemeChoice

# 상태 스트림에서 화면 설정이 바뀐 것을 알리는 사건의 이름.
EVENT_UI_SETTINGS = "ui_settings"


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class UiSettingsView(_Schema):
    """
    화면 설정.

    @param theme: 고른 테마
    @param locale: 표시 언어
    @param motion: 움직임 줄이기
    """

    theme: ThemeChoice
    locale: Locale
    motion: MotionChoice


class UiSettingsBody(_Schema):
    """화면 설정을 바꾸는 요청. 적은 항목만 바꿉니다."""

    theme: ThemeChoice | None = None
    locale: Locale | None = None
    motion: MotionChoice | None = None
