"""
@file ui_settings.py
@description schema — 화면 설정(테마, 표시 언어, 움직임 줄이기, 막의 투명도, 판의 바탕 진하기)의 요청과 응답 모양입니다(UI-08, UI-12, UI-20, UX-01).
@module backend.app.schemas.ui_settings
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from shared.config.settings import Locale
from shared.domain.ui import (
    PANEL_OPACITY_MAX,
    PANEL_OPACITY_MIN,
    VEIL_TRANSPARENCY_MAX,
    VEIL_TRANSPARENCY_MIN,
    MotionChoice,
    ThemeChoice,
)

# 상태 스트림에서 화면 설정이 바뀐 것을 알리는 사건의 이름.
EVENT_UI_SETTINGS = "ui_settings"


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


# 막의 투명도(퍼센트). 고를 수 있는 범위 안의 정수만 받습니다.
VeilTransparency = Annotated[StrictInt, Field(ge=VEIL_TRANSPARENCY_MIN, le=VEIL_TRANSPARENCY_MAX)]


# 판의 바탕 진하기(퍼센트). 고를 수 있는 범위 안의 정수만 받습니다.
PanelOpacity = Annotated[StrictInt, Field(ge=PANEL_OPACITY_MIN, le=PANEL_OPACITY_MAX)]


class VeilView(_Schema):
    """
    화면 모드마다의 막의 투명도(퍼센트, UI-12).

    @param minimized: 최소화·음성 모드의 막
    @param maximized: 최대화 모드의 막
    """

    minimized: VeilTransparency
    maximized: VeilTransparency


class VeilBody(_Schema):
    """막의 투명도를 바꾸는 요청. 적은 모드만 바꿉니다."""

    minimized: VeilTransparency | None = None
    maximized: VeilTransparency | None = None


class UiSettingsView(_Schema):
    """
    화면 설정.

    @param theme: 고른 테마
    @param locale: 표시 언어
    @param motion: 움직임 줄이기
    @param veil: 화면 모드마다의 막의 투명도
    @param panel_opacity: 판의 바탕 진하기(퍼센트, UX-01). 고른 적이 없으면 None이고 테마의 값을 따릅니다.
    """

    theme: ThemeChoice
    locale: Locale
    motion: MotionChoice
    veil: VeilView
    panel_opacity: PanelOpacity | None


class UiSettingsBody(_Schema):
    """화면 설정을 바꾸는 요청. 적은 항목만 바꿉니다."""

    theme: ThemeChoice | None = None
    locale: Locale | None = None
    motion: MotionChoice | None = None
    veil: VeilBody | None = None
    panel_opacity: PanelOpacity | None = None
