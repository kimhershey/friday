"""
@file display_service.py
@description service 계층(SVC-HOST) — 프라이데이 화면의 모드(최소화·음성, 최대화), 보조 모니터에 띄울 것, 말로 여는 기능 창, 눈으로 봐야 할 내용이 생겼을 때 화면을 여는 일을 맡습니다(UI-11, UI-12, UI-13, UI-17).
@module backend.app.services.display_service

표시 창은 호스트 에이전트가 띄우고 숨깁니다. 화면의 최소화 단추는 여기로 오고, 트레이 아이콘이나
단축키로 바꾼 모드는 호스트 에이전트가 알려 옵니다. 어느 쪽에서 바뀌어도 상태 전달 서비스로 화면에 알립니다.
말이나 글로 시킨 모드 바꾸기와 기능 창 열기는 도구(tools/display_tools.py)가 여기로 옵니다.
보조 모니터에 띄울 것은 설정 창에서 고르고 settings 테이블에 둡니다. 화면 모드와 함께 호스트 에이전트에 알립니다.
눈으로 봐야 할 내용이 생겼을 때 할 일(최대화 모드로 바꿔 보여 줌, 모드는 두고 말로 알림)도 설정 창에서 고릅니다.
"""

import logging
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas.voice_status import (
    EVENT_DISPLAY,
    EVENT_WINDOW,
    DisplayStatus,
    WindowCommand,
)
from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from backend.app.services.status_stream_service import StatusStreamService
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import (
    DEFAULT_SECONDARY_VIEW,
    DEFAULT_VISUAL_CONTENT_ACTION,
    FeatureWindow,
    ScreenMode,
    SecondaryView,
    VisualContentAction,
)
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    CAPABILITY_DISPLAY,
    KIND_DISPLAY_MODE,
    KIND_DISPLAY_SET_MODE,
    DisplayMode,
)

logger = logging.getLogger(__name__)

_SECONDARY_VIEW_KEY = "display.secondary_view"
VISUAL_CONTENT_KEY = "display.visual_content"


def _read_secondary_view(stored: Any) -> SecondaryView:
    """저장된 값을 보조 모니터에 띄울 것으로 읽습니다. 없거나 모르는 값이면 기본값입니다."""
    try:
        return SecondaryView(stored)
    except ValueError:
        return DEFAULT_SECONDARY_VIEW


def _read_visual_content(stored: Any) -> VisualContentAction:
    """저장된 값을 눈으로 봐야 할 내용이 생겼을 때 할 일로 읽습니다. 없거나 모르는 값이면 기본값입니다."""
    try:
        return VisualContentAction(stored)
    except ValueError:
        return DEFAULT_VISUAL_CONTENT_ACTION


class DisplayService:
    """화면 표시 서비스."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        stream: StatusStreamService,
        initial_mode: ScreenMode,
        session_factory: SessionFactory | None = None,
    ) -> None:
        """
        @param host: 호스트 에이전트 연결. 화면 모드 메시지의 처리기를 여기에 등록합니다.
        @param stream: 모드를 화면으로 넘기는 상태 전달 서비스
        @param initial_mode: 호스트 에이전트가 모드를 알리기 전의 화면 모드
        @param session_factory: DB 세션을 만드는 공장. 없으면 보조 모니터에 띄울 것을 저장하지 않습니다.
        """
        self._host = host
        self._stream = stream
        self._session_factory = session_factory
        self._status = DisplayStatus(mode=initial_mode)
        self._visual_content = DEFAULT_VISUAL_CONTENT_ACTION

        host.router.register(KIND_DISPLAY_MODE, DisplayMode, self._on_mode_reported)
        self._stream.publish(EVENT_DISPLAY, self._status, keep=True)

    @property
    def status(self) -> DisplayStatus:
        """지금의 화면 표시 상태."""
        return self._status

    @property
    def host_message(self) -> DisplayMode:
        """호스트 에이전트에 알릴 지금의 화면 모드와 보조 모니터에 띄울 것."""
        return DisplayMode(mode=self._status.mode, secondary=self._status.secondary_view)

    @property
    def visual_content(self) -> VisualContentAction:
        """눈으로 봐야 할 내용이 생겼을 때 할 일."""
        return self._visual_content

    async def load(self) -> bool:
        """
        저장해 둔 보조 모니터에 띄울 것과, 눈으로 봐야 할 내용이 생겼을 때 할 일을 읽어 듭니다. 백엔드가 뜰 때 한 번 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다. 그때는 기본값으로 돕니다.

        @returns: 읽었으면 True
        """
        if self._session_factory is None:
            return False
        try:
            async with session_scope(self._session_factory) as session:
                settings = SettingsRepository(session)
                stored = await settings.get(_SECONDARY_VIEW_KEY)
                stored_action = await settings.get(VISUAL_CONTENT_KEY)
        except (SQLAlchemyError, OSError):
            logger.warning("화면 표시: 저장된 값을 읽지 못해 기본값으로 돕니다")
            return False
        self._apply_secondary(_read_secondary_view(stored))
        self._visual_content = _read_visual_content(stored_action)
        return True

    async def set_mode(self, mode: ScreenMode) -> DisplayStatus:
        """
        화면 모드를 바꿉니다. 표시 창을 다루는 호스트 에이전트가 붙어 있으면 창도 바꾸게 합니다.

        @param mode: 바꿀 화면 모드
        @returns: 바꾼 뒤의 상태
        """
        self._apply(mode)
        await self._tell_host()
        return self._status

    async def set_secondary_view(self, view: SecondaryView) -> DisplayStatus:
        """
        보조 모니터에 띄울 것을 바꿔 저장하고, 화면과 호스트 에이전트에 알립니다(UI-11, UI-12).

        @param view: 보조 모니터에 띄울 것
        @returns: 바꾼 뒤의 상태
        """
        if self._session_factory is not None:
            async with session_scope(self._session_factory) as session:
                await SettingsRepository(session).set(_SECONDARY_VIEW_KEY, view.value)
        self._apply_secondary(view)
        await self._tell_host()
        logger.info("보조 모니터에 띄울 것을 바꿨습니다 (view=%s)", view)
        return self._status

    async def set_visual_content(self, action: VisualContentAction) -> VisualContentAction:
        """
        눈으로 봐야 할 내용이 생겼을 때 할 일을 바꿔 저장합니다. 다음 답부터 따릅니다(UI-12).

        @param action: 할 일
        @returns: 바꾼 뒤의 값
        """
        if self._session_factory is not None:
            async with session_scope(self._session_factory) as session:
                await SettingsRepository(session).set(VISUAL_CONTENT_KEY, action.value)
        self._visual_content = action
        logger.info("눈으로 봐야 할 내용이 생겼을 때 할 일을 바꿨습니다 (action=%s)", action)
        return action

    async def show_visual_content(self) -> bool:
        """
        말로 주고받다가 눈으로 봐야 할 내용이 생겼을 때 부릅니다. 그렇게 고른 경우에만, 최소화·음성
        모드를 최대화 모드로 바꿔 답이 적힌 화면을 보여 줍니다(UI-12).

        화면을 독점하는 프로그램이 앞에 있고 그 위에 띄우지 않기로 했으면 호스트 에이전트가 따르지
        않고 지금의 모드를 다시 알려 옵니다. 그때는 최소화·음성 모드로 돌아갑니다.

        @returns: 최대화 모드로 바꾸려 했으면 True
        """
        if self._visual_content is not VisualContentAction.MAXIMIZE:
            return False
        if self._status.mode is ScreenMode.MAXIMIZED:
            return False
        self._apply(ScreenMode.MAXIMIZED)
        await self._tell_host(is_automatic=True)
        return True

    async def show_window(self, window: FeatureWindow) -> None:
        """
        주 화면에 기능 창 하나를 엽니다. 기능 창은 주 화면 위에 뜨므로 최대화 모드로 바꿉니다(UI-17).

        @param window: 열 기능 창
        """
        await self.set_mode(ScreenMode.MAXIMIZED)
        self._stream.publish(EVENT_WINDOW, WindowCommand(window=window), keep=False)

    def close_window(self) -> None:
        """주 화면에 열려 있는 기능 창을 닫습니다. 화면 모드는 그대로 둡니다."""
        self._stream.publish(EVENT_WINDOW, WindowCommand(window=None), keep=False)

    def _apply(self, mode: ScreenMode) -> None:
        if mode is self._status.mode:
            return
        self._status = self._status.model_copy(update={"mode": mode})
        self._stream.publish(EVENT_DISPLAY, self._status, keep=True)

    def _apply_secondary(self, view: SecondaryView) -> None:
        if view is self._status.secondary_view:
            return
        self._status = self._status.model_copy(update={"secondary_view": view})
        self._stream.publish(EVENT_DISPLAY, self._status, keep=True)

    async def _tell_host(self, *, is_automatic: bool = False) -> None:
        """
        표시 창을 다루는 호스트 에이전트가 붙어 있으면 지금의 모드와 보조 모니터에 띄울 것을 알립니다.

        @param is_automatic: 사용자가 시킨 것이 아니라 백엔드가 스스로 바꾼 모드인지
        """
        if not self._host.has_capability(CAPABILITY_DISPLAY):
            return
        message = self.host_message.model_copy(update={"is_automatic": is_automatic})
        was_sent = await self._host.send(KIND_DISPLAY_SET_MODE, message)
        if not was_sent:
            logger.warning("화면 모드를 호스트 에이전트에 알리지 못했습니다")

    async def _on_mode_reported(
        self, payload: DisplayMode, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 트레이 아이콘이나 말로 바꾼 모드입니다. 창은 이미 바뀌었으므로 화면에만 알립니다.
        self._apply(payload.mode)
