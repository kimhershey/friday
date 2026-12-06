"""
@file display_service.py
@description service 계층(SVC-HOST) — 프라이데이 화면의 모드(최소화·음성, 최대화)와 말로 여는 기능 창을 맡습니다(UI-13, UI-17).
@module backend.app.services.display_service

표시 창은 호스트 에이전트가 띄우고 숨깁니다. 화면의 최소화 단추는 여기로 오고, 트레이 아이콘이나
단축키로 바꾼 모드는 호스트 에이전트가 알려 옵니다. 어느 쪽에서 바뀌어도 상태 전달 서비스로 화면에 알립니다.
말이나 글로 시킨 모드 바꾸기와 기능 창 열기는 도구(tools/display_tools.py)가 여기로 옵니다.
"""

import logging

from backend.app.schemas.voice_status import (
    EVENT_DISPLAY,
    EVENT_WINDOW,
    DisplayStatus,
    WindowCommand,
)
from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from backend.app.services.status_stream_service import StatusStreamService
from shared.domain.display import FeatureWindow, ScreenMode
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    CAPABILITY_DISPLAY,
    KIND_DISPLAY_MODE,
    KIND_DISPLAY_SET_MODE,
    DisplayMode,
)

logger = logging.getLogger(__name__)


class DisplayService:
    """화면 표시 서비스."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        stream: StatusStreamService,
        initial_mode: ScreenMode,
    ) -> None:
        """
        @param host: 호스트 에이전트 연결. 화면 모드 메시지의 처리기를 여기에 등록합니다.
        @param stream: 모드를 화면으로 넘기는 상태 전달 서비스
        @param initial_mode: 호스트 에이전트가 모드를 알리기 전의 화면 모드
        """
        self._host = host
        self._stream = stream
        self._status = DisplayStatus(mode=initial_mode)

        host.router.register(KIND_DISPLAY_MODE, DisplayMode, self._on_mode_reported)
        self._stream.publish(EVENT_DISPLAY, self._status, keep=True)

    @property
    def status(self) -> DisplayStatus:
        """지금의 화면 표시 상태."""
        return self._status

    async def set_mode(self, mode: ScreenMode) -> DisplayStatus:
        """
        화면 모드를 바꿉니다. 표시 창을 다루는 호스트 에이전트가 붙어 있으면 창도 바꾸게 합니다.

        @param mode: 바꿀 화면 모드
        @returns: 바꾼 뒤의 상태
        """
        self._apply(mode)
        if self._host.has_capability(CAPABILITY_DISPLAY):
            was_sent = await self._host.send(KIND_DISPLAY_SET_MODE, DisplayMode(mode=mode))
            if not was_sent:
                logger.warning("화면 모드를 호스트 에이전트에 알리지 못했습니다")
        return self._status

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
        self._status = DisplayStatus(mode=mode)
        self._stream.publish(EVENT_DISPLAY, self._status, keep=True)

    async def _on_mode_reported(
        self, payload: DisplayMode, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 트레이 아이콘이나 말로 바꾼 모드입니다. 창은 이미 바뀌었으므로 화면에만 알립니다.
        self._apply(payload.mode)
