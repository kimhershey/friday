"""
@file agent_server.py
@description 작업 실행기 — IF-08의 듣는 쪽. 호스트 에이전트가 붙으면 지금 울려야 하는 알람의 목록을 보냅니다.
@module scheduler.link.agent_server

websockets 라이브러리로 이 PC 안에서만 접속을 받습니다. 서비스 토큰이 맞지 않으면 연결을 받지 않습니다.
마지막 목록을 기억해 두었다가 새로 붙은 호스트 에이전트에 바로 보내므로, 연결이 끊겼다 붙어도
울리던 알람은 이어서 울리고 그친 알람은 그칩니다.
"""

import asyncio
import logging
from collections.abc import Sequence
from http import HTTPStatus

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import WebSocketException
from websockets.http11 import Request, Response

from scheduler.timing.ports import AlarmBell
from shared.config.settings import SchedulerAgentLinkSettings
from shared.protocol.alarm_link import (
    KIND_ALARM_RINGING,
    KIND_SCHEDULER_QUIT,
    AlarmRinging,
    RingingAlarm,
)
from shared.protocol.envelope import Envelope, ProtocolError
from shared.protocol.service_token import extract_bearer_token, verify_service_token

logger = logging.getLogger(__name__)


class AgentLinkServer(AlarmBell):
    """
    호스트 에이전트의 연결을 받는 서버.

    @param settings: 듣는 주소와 서비스 토큰
    """

    def __init__(self, settings: SchedulerAgentLinkSettings) -> None:
        self._settings = settings
        self._connections: set[ServerConnection] = set()
        self._alarms: tuple[RingingAlarm, ...] = ()
        self._port: int | None = None
        self._listening = asyncio.Event()
        # 끝내 달라는 청이 오면 켤 신호. 도는 동안에만 들고 있습니다.
        self._stop_event: asyncio.Event | None = None

    @property
    def port(self) -> int:
        """
        듣고 있는 포트. 포트를 0으로 주었을 때 실제로 잡힌 값을 알려 줍니다.

        @raises RuntimeError: 아직 듣고 있지 않을 때
        """
        if self._port is None:
            raise RuntimeError("아직 듣고 있지 않습니다")
        return self._port

    async def wait_listening(self) -> None:
        """듣기 시작할 때까지 기다립니다."""
        await self._listening.wait()

    def _message(self) -> str:
        """지금의 목록을 보낼 글로 만듭니다."""
        return Envelope.wrap(KIND_ALARM_RINGING, AlarmRinging(alarms=self._alarms)).encode()

    def _check_token(self, connection: ServerConnection, request: Request) -> Response | None:
        """서비스 토큰이 맞지 않으면 연결을 받지 않습니다."""
        presented = extract_bearer_token(request.headers.get("Authorization"))
        expected = self._settings.token.get_secret_value()
        if verify_service_token(presented, expected):
            return None
        logger.warning("서비스 토큰이 맞지 않는 연결을 거절했습니다")
        return connection.respond(HTTPStatus.UNAUTHORIZED, "")

    async def _serve_one(self, connection: ServerConnection) -> None:
        """붙은 호스트 에이전트 하나에 지금의 목록을 보내고, 끊길 때까지 둡니다."""
        self._connections.add(connection)
        logger.info("호스트 에이전트가 붙었습니다")
        try:
            await connection.send(self._message())
            async for raw in connection:
                self._handle(raw)
        except WebSocketException:
            pass
        finally:
            self._connections.discard(connection)
            logger.info("호스트 에이전트와의 연결이 끊겼습니다")

    def _handle(self, raw: str | bytes) -> None:
        """호스트 에이전트가 보낸 메시지 하나를 다룹니다. 모르는 종류와 규약에 맞지 않는 것은 버립니다."""
        if isinstance(raw, bytes):
            return
        try:
            envelope = Envelope.decode(raw)
        except ProtocolError:
            logger.warning("호스트 에이전트가 보낸 메시지가 규약과 달라 버렸습니다")
            return
        if envelope.kind != KIND_SCHEDULER_QUIT:
            return
        # 트레이의 "종료"입니다. 종료 신호를 받았을 때와 같이 모두 내립니다.
        logger.info("호스트 에이전트가 종료를 청했습니다. 프라이데이를 끝냅니다.")
        if self._stop_event is not None:
            self._stop_event.set()

    async def show(self, alarms: Sequence[RingingAlarm]) -> None:
        """지금 울려야 하는 알람의 전체 목록을 기억하고, 붙어 있는 호스트 에이전트에 보냅니다."""
        self._alarms = tuple(alarms)
        message = self._message()
        for connection in list(self._connections):
            try:
                await connection.send(message)
            except WebSocketException:
                # 끊긴 연결은 받는 쪽 루프가 정리합니다. 다시 붙으면 마지막 목록을 받습니다.
                continue

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 연결을 받습니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        settings = self._settings
        self._stop_event = stop_event
        async with serve(
            self._serve_one, settings.host, settings.port, process_request=self._check_token
        ) as server:
            self._port = next(iter(server.sockets)).getsockname()[1]
            self._listening.set()
            await stop_event.wait()
        self._listening.clear()
        self._stop_event = None
