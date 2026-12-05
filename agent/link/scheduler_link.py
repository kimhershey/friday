"""
@file scheduler_link.py
@description 연결(HST-LINK) — IF-08. 작업 실행기에 붙어, 지금 울려야 하는 알람의 목록을 받습니다(SC-02).
@module agent.link.scheduler_link

끊기면 간격을 늘려 가며 다시 잇습니다. 다시 붙으면 작업 실행기가 마지막 목록을 바로 보내 주므로,
끊긴 동안에는 받아 둔 목록을 그대로 둡니다(울리던 알람은 계속 울립니다).
"""

import asyncio
import logging
from collections.abc import Callable, Sequence

from pydantic import ValidationError

from agent.link.ports import LinkChannel, LinkClosedError, LinkConnector
from shared.config.settings import SchedulerAgentLinkSettings
from shared.protocol.alarm_link import (
    KIND_ALARM_RINGING,
    KIND_SCHEDULER_QUIT,
    AlarmRinging,
    RingingAlarm,
    SchedulerQuit,
)
from shared.protocol.envelope import Envelope, ProtocolError
from shared.protocol.service_token import build_authorization_value

logger = logging.getLogger(__name__)

AlarmListener = Callable[[Sequence[RingingAlarm]], None]


class SchedulerLink:
    """
    작업 실행기와의 연결.

    @param connector: 연결을 여는 방법
    @param settings: 붙을 주소, 서비스 토큰, 다시 잇는 간격
    @param on_alarms: 울려야 하는 알람의 목록을 받을 때마다 부르는 함수
    """

    def __init__(
        self,
        *,
        connector: LinkConnector,
        settings: SchedulerAgentLinkSettings,
        on_alarms: AlarmListener,
    ) -> None:
        self._connector = connector
        self._settings = settings
        self._headers = {
            "Authorization": build_authorization_value(settings.token.get_secret_value())
        }
        self._on_alarms = on_alarms
        self._is_connected = False
        # 열려 있는 연결. 끝내 달라는 청을 보낼 때 씁니다.
        self._channel: LinkChannel | None = None

    @property
    def is_connected(self) -> bool:
        """작업 실행기에 붙어 있는지."""
        return self._is_connected

    async def request_quit(self) -> bool:
        """
        프라이데이를 모두 끝내 달라고 작업 실행기에 청합니다(트레이의 "종료").

        @returns: 청을 보냈으면 True. 작업 실행기에 붙어 있지 않으면 False
        """
        channel = self._channel
        if channel is None:
            return False
        try:
            await channel.send_text(Envelope.wrap(KIND_SCHEDULER_QUIT, SchedulerQuit()).encode())
        except LinkClosedError:
            return False
        return True

    def _handle(self, raw: str) -> None:
        """받은 메시지 하나를 다룹니다. 모르는 종류와 규약에 맞지 않는 것은 버립니다."""
        try:
            envelope = Envelope.decode(raw)
            if envelope.kind != KIND_ALARM_RINGING:
                return
            ringing = AlarmRinging.model_validate(envelope.payload)
        except (ProtocolError, ValidationError):
            logger.warning("작업 실행기가 보낸 메시지가 규약과 달라 버렸습니다")
            return
        self._on_alarms(ringing.alarms)

    async def _run_session(self, stop_event: asyncio.Event) -> None:
        """연결 하나를 열고, 끊기거나 멈추라는 신호가 올 때까지 메시지를 받습니다."""
        async with self._connector.connect(self._settings.url, self._headers) as channel:
            self._is_connected = True
            self._channel = channel
            logger.info("작업 실행기에 붙었습니다")
            stopping = asyncio.create_task(stop_event.wait())
            try:
                while not stop_event.is_set():
                    receiving = asyncio.create_task(channel.receive_text())
                    await asyncio.wait({receiving, stopping}, return_when=asyncio.FIRST_COMPLETED)
                    if not receiving.done():
                        receiving.cancel()
                        return
                    self._handle(receiving.result())
            finally:
                self._channel = None
                stopping.cancel()

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 연결을 유지합니다.

        @param stop_event: 켜지면 연결을 닫고 돌아옵니다.
        """
        delay_seconds = self._settings.reconnect_min_seconds
        while not stop_event.is_set():
            try:
                await self._run_session(stop_event)
            except LinkClosedError:
                # 한 번이라도 붙었다가 끊긴 것이면 곧바로 다시 잇습니다.
                if self._is_connected:
                    delay_seconds = self._settings.reconnect_min_seconds
                logger.info(
                    "작업 실행기와의 연결이 끊겼습니다. %.1f초 뒤 다시 잇습니다.", delay_seconds
                )
            finally:
                self._is_connected = False

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay_seconds)
            except TimeoutError:
                delay_seconds = min(self._settings.reconnect_max_seconds, delay_seconds * 2)
