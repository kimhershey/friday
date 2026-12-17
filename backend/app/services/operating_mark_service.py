"""
@file operating_mark_service.py
@description service 계층(SVC-TOOL) — 프라이데이가 방금 조작한 창을 화면에 알립니다(UI-16).
@module backend.app.services.operating_mark_service

도구가 창을 다루면 그 창의 이름과 자리를 상태 스트림으로 보내고, 정해 둔 시간이 지나면 지웁니다.
화면 조작처럼 오래 걸리는 동작은 하는 동안 표시를 붙잡아 두고(`hold`), 끝나면 바로 지웁니다(`clear`).
화면은 그 자리에 테두리와 "프라이데이 조작 중" 꼬리표를 그립니다. 자리는 모든 모니터를 잇는 하나의
좌표계의 실제 화소이고, 화면의 좌표로 옮기는 일은 웹이 합니다.
"""

import asyncio

from backend.app.schemas.voice_status import EVENT_OPERATING, OperatingStatus, OperatingWindow
from backend.app.services.status_stream_service import StatusStreamService
from shared.protocol.host_control import ScreenRect

_NOTHING = OperatingStatus(window=None)


class OperatingMarkService:
    """조작 중인 창의 표시를 맡는 서비스."""

    def __init__(self, *, stream: StatusStreamService, hold_seconds: float) -> None:
        """
        @param stream: 표시를 화면으로 넘기는 상태 전달 서비스
        @param hold_seconds: 표시를 남겨 두는 시간(초). 0이면 표시하지 않습니다.
        """
        self._stream = stream
        self._hold_seconds = hold_seconds
        self._clearing: asyncio.Task[None] | None = None
        self._stream.publish(EVENT_OPERATING, _NOTHING, keep=True)

    def show(self, name: str, rect: ScreenRect) -> None:
        """
        방금 조작한 창을 화면에 알립니다. 앞서 알린 창은 이것으로 바뀝니다.

        @param name: 창을 가진 프로그램의 이름
        @param rect: 창의 자리(실제 화소)
        """
        if self._hold_seconds <= 0:
            return
        window = OperatingWindow(
            name=name, left=rect.left, top=rect.top, width=rect.width, height=rect.height
        )
        self._stop_clearing()
        self._stream.publish(EVENT_OPERATING, OperatingStatus(window=window), keep=True)
        self._clearing = asyncio.create_task(self._clear_later())

    def hold(self, name: str, rect: ScreenRect) -> None:
        """
        지금 조작하고 있는 창을 화면에 알리고, 지울 때까지 둡니다. 창이 움직이면 다시 부릅니다.

        @param name: 창을 가진 프로그램의 이름
        @param rect: 창의 자리(실제 화소)
        """
        if self._hold_seconds <= 0:
            return
        window = OperatingWindow(
            name=name, left=rect.left, top=rect.top, width=rect.width, height=rect.height
        )
        self._stop_clearing()
        self._stream.publish(EVENT_OPERATING, OperatingStatus(window=window), keep=True)

    def clear(self) -> None:
        """표시를 바로 지웁니다."""
        self._stop_clearing()
        self._stream.publish(EVENT_OPERATING, _NOTHING, keep=True)

    async def aclose(self) -> None:
        """지우려고 기다리던 일을 그만둡니다. 백엔드가 내려갈 때 부릅니다."""
        clearing = self._clearing
        self._stop_clearing()
        if clearing is not None:
            await asyncio.gather(clearing, return_exceptions=True)

    def _stop_clearing(self) -> None:
        if self._clearing is not None:
            self._clearing.cancel()
            self._clearing = None

    async def _clear_later(self) -> None:
        """정해 둔 시간이 지나면 표시를 지웁니다."""
        await asyncio.sleep(self._hold_seconds)
        self._clearing = None
        self._stream.publish(EVENT_OPERATING, _NOTHING, keep=True)
