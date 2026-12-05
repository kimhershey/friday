"""
@file host_status_service.py
@description service 계층(SVC-HOST) — 호스트 에이전트의 트레이와 표시 창이 화면과 같은 상태를 보이도록 음성 상태와 화면 모드를 알려 줍니다(HST-STAT-01).
@module backend.app.services.host_status_service

호스트 에이전트는 듣기 상태만 압니다. 생각하는 중, 수행 중, 승인 대기는 백엔드만 알기 때문에,
붙었을 때 한 번 알리고 그 뒤로는 바뀔 때마다 알립니다.
"""

import asyncio
import logging

from backend.app.schemas.voice_status import VoiceStatus
from backend.app.services.display_service import DisplayService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.voice_session_service import VoiceSessionService
from shared.domain.voice import VoiceState
from shared.protocol.host_link import (
    CAPABILITY_DISPLAY,
    CAPABILITY_STATUS,
    KIND_DISPLAY_SET_MODE,
    KIND_VOICE_STATE,
    DisplayMode,
    VoiceStateNotice,
)

logger = logging.getLogger(__name__)


class HostStatusService:
    """호스트 에이전트에 상태를 알리는 서비스."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        voice: VoiceSessionService,
        display: DisplayService,
    ) -> None:
        """
        @param host: 호스트 에이전트 연결
        @param voice: 음성 세션. 상태가 바뀔 때마다 알려 달라고 등록합니다.
        @param display: 화면 표시 서비스. 붙은 호스트 에이전트에 지금의 화면 모드를 알립니다.
        """
        self._host = host
        self._voice = voice
        self._display = display
        # 붙어 있는 호스트 에이전트에 마지막으로 알린 음성 상태. 새로 붙으면 다시 알립니다.
        self._sent: VoiceState | None = None
        self._needs_mode = False
        self._pump: asyncio.Task[None] | None = None

        host.add_connection_listener(self._on_connection_change)
        voice.add_status_listener(self._on_voice_status)

    async def aclose(self) -> None:
        """알리던 일을 그만두고 끝나기를 기다립니다."""
        pump = self._pump
        if pump is None:
            return
        pump.cancel()
        await asyncio.gather(pump, return_exceptions=True)

    async def drain(self) -> None:
        """알리던 일이 끝나기를 기다립니다. 테스트에서 씁니다."""
        if self._pump is not None:
            await self._pump

    def _on_connection_change(self, is_connected: bool) -> None:
        # 새로 붙은 호스트 에이전트는 아무것도 모르므로 처음부터 알립니다.
        self._sent = None
        self._needs_mode = is_connected
        if is_connected:
            self._wake()

    def _on_voice_status(self, _status: VoiceStatus) -> None:
        self._wake()

    def _wake(self) -> None:
        """알릴 것이 생겼습니다. 알리는 일이 돌고 있지 않으면 띄웁니다."""
        if self._pump is not None and not self._pump.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # 이벤트 루프 밖에서 바뀐 상태입니다(테스트). 다음에 바뀔 때 마지막 상태가 함께 갑니다.
            return
        self._pump = loop.create_task(self._send_changes())

    async def _send_changes(self) -> None:
        """알린 것과 지금이 같아질 때까지 알립니다. 보내는 사이에 또 바뀌어도 마지막 것이 갑니다."""
        while True:
            if self._needs_mode:
                self._needs_mode = False
                await self._send_mode()
                continue
            state = self._voice.status.state
            if state is self._sent or not self._host.has_capability(CAPABILITY_STATUS):
                return
            was_sent = await self._host.send(KIND_VOICE_STATE, VoiceStateNotice(state=state))
            if not was_sent:
                return
            self._sent = state

    async def _send_mode(self) -> None:
        if not self._host.has_capability(CAPABILITY_DISPLAY):
            return
        mode = self._display.status.mode
        await self._host.send(KIND_DISPLAY_SET_MODE, DisplayMode(mode=mode))
