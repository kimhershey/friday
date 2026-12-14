"""
@file ui_settings_service.py
@description service 계층 — 설정 창에서 바꾸는 화면 설정(테마, 표시 언어, 움직임 줄이기, 막의 투명도, 판의 바탕 진하기)을 맡습니다(UI-08, UI-12, UI-20, UX-01).
@module backend.app.services.ui_settings_service

값은 settings 테이블에 두고, 바뀌면 상태 전달 서비스로 열려 있는 모든 화면(주 화면, 오버레이)에 알립니다.
저장된 값이 없으면 테마는 어두운 주황, 표시 언어는 환경변수(FRIDAY_LOCALE)의 값, 움직임은 운영체제의 설정을 따르고,
막의 투명도는 최소화·음성 모드 80퍼센트, 최대화 모드 86퍼센트입니다. 판의 바탕 진하기는 고른 적이 없으면 테마의 값을 따릅니다.
"""

import logging
from typing import Any

from backend.app.schemas.ui_settings import (
    EVENT_UI_SETTINGS,
    UiSettingsBody,
    UiSettingsView,
    VeilView,
)
from backend.app.services.status_stream_service import StatusStreamService
from shared.config.settings import Locale
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.ui import (
    DEFAULT_MAXIMIZED_VEIL,
    DEFAULT_MINIMIZED_VEIL,
    PANEL_OPACITY_MAX,
    PANEL_OPACITY_MIN,
    VEIL_TRANSPARENCY_MAX,
    VEIL_TRANSPARENCY_MIN,
    MotionChoice,
    ThemeChoice,
)

logger = logging.getLogger(__name__)

_PREFIX = "ui."
_THEME_KEY = "ui.theme"
_LOCALE_KEY = "ui.locale"
_MOTION_KEY = "ui.motion"
_MINIMIZED_VEIL_KEY = "ui.veil_minimized"
_MAXIMIZED_VEIL_KEY = "ui.veil_maximized"
_PANEL_OPACITY_KEY = "ui.panel_opacity"


def _read_theme(stored: Any) -> ThemeChoice:
    """저장된 값을 테마로 읽습니다. 없거나 모르는 값이면 기본 테마입니다."""
    try:
        return ThemeChoice(stored)
    except ValueError:
        return ThemeChoice.DARK


def _read_locale(stored: Any, default: Locale) -> Locale:
    """저장된 값을 표시 언어로 읽습니다. 없거나 모르는 값이면 기본 언어입니다."""
    try:
        return Locale(stored)
    except ValueError:
        return default


def _read_motion(stored: Any) -> MotionChoice:
    """저장된 값을 움직임 줄이기로 읽습니다. 없거나 모르는 값이면 운영체제를 따릅니다."""
    try:
        return MotionChoice(stored)
    except ValueError:
        return MotionChoice.OS


def _read_veil(stored: Any, default: int) -> int:
    """저장된 값을 막의 투명도로 읽습니다. 없거나 범위 밖이면 기본값입니다."""
    # bool은 int의 한 갈래라 따로 거릅니다.
    if not isinstance(stored, int) or isinstance(stored, bool):
        return default
    if not VEIL_TRANSPARENCY_MIN <= stored <= VEIL_TRANSPARENCY_MAX:
        return default
    return stored


def _read_panel_opacity(stored: Any) -> int | None:
    """저장된 값을 판의 바탕 진하기로 읽습니다. 없거나 범위 밖이면 None(테마의 값을 따름)입니다."""
    # bool은 int의 한 갈래라 따로 거릅니다.
    if not isinstance(stored, int) or isinstance(stored, bool):
        return None
    if not PANEL_OPACITY_MIN <= stored <= PANEL_OPACITY_MAX:
        return None
    return stored


class UiSettingsService:
    """화면 설정 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        stream: StatusStreamService,
        default_locale: Locale,
    ) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param stream: 바뀐 설정을 화면으로 넘기는 상태 전달 서비스
        @param default_locale: 저장된 값이 없을 때의 표시 언어
        """
        self._session_factory = session_factory
        self._stream = stream
        self._default_locale = default_locale

    async def get_settings(self) -> UiSettingsView:
        """화면 설정을 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get_by_prefix(_PREFIX)
        return UiSettingsView(
            theme=_read_theme(stored.get(_THEME_KEY)),
            locale=_read_locale(stored.get(_LOCALE_KEY), self._default_locale),
            motion=_read_motion(stored.get(_MOTION_KEY)),
            veil=VeilView(
                minimized=_read_veil(stored.get(_MINIMIZED_VEIL_KEY), DEFAULT_MINIMIZED_VEIL),
                maximized=_read_veil(stored.get(_MAXIMIZED_VEIL_KEY), DEFAULT_MAXIMIZED_VEIL),
            ),
            panel_opacity=_read_panel_opacity(stored.get(_PANEL_OPACITY_KEY)),
        )

    async def update_settings(self, body: UiSettingsBody) -> UiSettingsView:
        """
        화면 설정에서 적은 항목만 바꾸고, 열려 있는 화면에 알립니다.

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 설정
        """
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            if body.theme is not None:
                await repository.set(_THEME_KEY, body.theme.value)
            if body.locale is not None:
                await repository.set(_LOCALE_KEY, body.locale.value)
            if body.motion is not None:
                await repository.set(_MOTION_KEY, body.motion.value)
            if body.veil is not None and body.veil.minimized is not None:
                await repository.set(_MINIMIZED_VEIL_KEY, body.veil.minimized)
            if body.veil is not None and body.veil.maximized is not None:
                await repository.set(_MAXIMIZED_VEIL_KEY, body.veil.maximized)
            if body.panel_opacity is not None:
                await repository.set(_PANEL_OPACITY_KEY, body.panel_opacity)

        view = await self.get_settings()
        # 나중에 붙는 화면도 받도록 지금 값으로 남깁니다.
        self._stream.publish(EVENT_UI_SETTINGS, view, keep=True)
        logger.info(
            "화면 설정을 바꿨습니다 (theme=%s, locale=%s, motion=%s)",
            view.theme,
            view.locale,
            view.motion,
        )
        return view
