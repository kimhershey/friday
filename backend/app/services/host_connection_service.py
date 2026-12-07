"""
@file host_connection_service.py
@description service 계층(SVC-HOST-02) — 호스트 에이전트와의 연결(IF-03)을 맡습니다.
@module backend.app.services.host_connection_service

메시지 종류마다 처리기를 등록하는 구조라, 음성·명령·상태 메시지와 승인 대기 알림을
해당 구현 단계에서 등록만 더하면 됩니다(PRE-04, PRE-10).
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel

from backend.app.ports.host_link_transport import HostLinkClosedError, HostLinkTransport
from shared.protocol.envelope import Envelope, ProtocolError
from shared.protocol.host_link import (
    KIND_HOST_HELLO,
    KIND_HOST_WELCOME,
    KIND_LINK_ERROR,
    KIND_LINK_PING,
    KIND_LINK_PONG,
    HostHello,
    HostWelcome,
    LinkError,
    LinkPing,
    LinkPong,
)
from shared.protocol.router import MessageRouter

logger = logging.getLogger(__name__)

# 닫는 이유 코드(WebSocket의 응용 영역 4000번대).
CLOSE_CODE_REPLACED = 4000
CLOSE_CODE_PROTOCOL = 4002

# 연결 하나가 규약 오류를 이만큼 내면 끊습니다.
_MAX_PROTOCOL_ERRORS = 5

# 호스트 에이전트가 붙거나 떨어졌을 때 불리는 함수. 붙었으면 True를 받습니다.
type ConnectionListener = Callable[[bool], None]


@dataclass
class HostConnection:
    """
    호스트 에이전트와의 연결 하나의 상태.

    @param transport: 메시지를 주고받는 연결
    @param hello: 자기소개. 받기 전에는 None
    @param protocol_errors: 이 연결에서 난 규약 오류의 수
    """

    transport: HostLinkTransport
    hello: HostHello | None = None
    protocol_errors: int = 0
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> None:
        """
        메시지 하나를 보냅니다. 동시에 보내도 섞이지 않게 줄을 세웁니다.

        @param kind: 메시지 종류
        @param payload: 내용 모델
        @param reply_to: 답하는 요청의 식별 값
        """
        envelope = Envelope.wrap(kind, payload, reply_to=reply_to)
        async with self.send_lock:
            await self.transport.send_text(envelope.encode())


class HostConnectionService:
    """호스트 에이전트 연결 서비스. 호스트 에이전트는 한 번에 하나만 붙습니다."""

    def __init__(self, heartbeat_seconds: float) -> None:
        """
        @param heartbeat_seconds: 호스트 에이전트에 알려 줄 ping 간격
        """
        self._heartbeat_seconds = heartbeat_seconds
        self._current: HostConnection | None = None
        self._listeners: list[ConnectionListener] = []
        self._router: MessageRouter[HostConnection] = MessageRouter()
        self._router.register(KIND_HOST_HELLO, HostHello, self._on_hello)
        self._router.register(KIND_LINK_PING, LinkPing, self._on_ping)
        self._router.register(KIND_LINK_PONG, LinkPong, self._on_pong)
        self._router.register(KIND_LINK_ERROR, LinkError, self._on_error)

    @property
    def router(self) -> MessageRouter[HostConnection]:
        """수신 처리기 등록부. 다른 서비스가 자기 메시지 종류를 여기에 등록합니다."""
        return self._router

    @property
    def is_connected(self) -> bool:
        """자기소개까지 마친 호스트 에이전트가 붙어 있는지."""
        return self._current is not None and self._current.hello is not None

    @property
    def hello(self) -> HostHello | None:
        """붙어 있는 호스트 에이전트의 자기소개. 붙어 있지 않으면 None."""
        if self._current is None:
            return None
        return self._current.hello

    def add_connection_listener(self, listener: ConnectionListener) -> None:
        """
        호스트 에이전트가 붙거나 떨어질 때 불릴 함수를 등록합니다.

        @param listener: 자기소개를 마치면 True, 연결이 사라지면 False를 받는 함수
        """
        self._listeners.append(listener)

    def has_capability(self, capability: str) -> bool:
        """
        붙어 있는 호스트 에이전트가 그 기능을 할 수 있다고 알렸는지 봅니다.

        @param capability: 기능 이름(`shared.protocol.host_link`의 CAPABILITY_ 값)
        @returns: 붙어 있고 그 기능을 알렸으면 True
        """
        if self._current is None or self._current.hello is None:
            return False
        return capability in self._current.hello.capabilities

    async def send(self, kind: str, payload: BaseModel) -> bool:
        """
        붙어 있는 호스트 에이전트에 메시지를 보냅니다.

        @param kind: 메시지 종류
        @param payload: 내용 모델
        @returns: 보냈으면 True. 붙어 있지 않거나 보내는 중에 끊겼으면 False
        """
        connection = self._current
        if connection is None or connection.hello is None:
            return False
        try:
            await connection.send(kind, payload)
        except HostLinkClosedError:
            return False
        return True

    async def send_envelope(self, envelope: Envelope) -> bool:
        """
        이미 만든 봉투를 붙어 있는 호스트 에이전트에 보냅니다. 답을 기다리는 쪽이 식별 값을 먼저 알아야 할 때 씁니다.

        @param envelope: 보낼 봉투
        @returns: 보냈으면 True. 붙어 있지 않거나 보내는 중에 끊겼으면 False
        """
        connection = self._current
        if connection is None or connection.hello is None:
            return False
        try:
            async with connection.send_lock:
                await connection.transport.send_text(envelope.encode())
        except HostLinkClosedError:
            return False
        return True

    async def serve(self, transport: HostLinkTransport) -> None:
        """
        연결 하나를 끝날 때까지 맡습니다. 새 연결이 오면 앞선 연결을 닫습니다.

        @param transport: 서비스 토큰 확인을 마친 연결
        """
        connection = HostConnection(transport=transport)

        # 1) 호스트 에이전트가 다시 뜬 경우이므로 앞선 연결을 정리합니다.
        previous = self._current
        self._current = connection
        if previous is not None:
            if previous.hello is not None:
                self._notify(is_connected=False)
            await previous.transport.close(CLOSE_CODE_REPLACED, "replaced by a new connection")

        # 2) 닫힐 때까지 메시지를 받아 처리기로 넘깁니다.
        try:
            await self._receive_loop(connection)
        except HostLinkClosedError:
            logger.info("호스트 에이전트 연결이 닫혔습니다")
        finally:
            if self._current is connection:
                self._current = None
                if connection.hello is not None:
                    self._notify(is_connected=False)

    def _notify(self, *, is_connected: bool) -> None:
        for listener in self._listeners:
            listener(is_connected)

    async def _receive_loop(self, connection: HostConnection) -> None:
        while True:
            raw = await connection.transport.receive_text()
            try:
                envelope = Envelope.decode(raw)
                await self._router.dispatch(envelope, connection)
            except ProtocolError as error:
                await self._report_protocol_error(connection, error)
                if connection.protocol_errors >= _MAX_PROTOCOL_ERRORS:
                    await connection.transport.close(CLOSE_CODE_PROTOCOL, "too many errors")
                    return

    async def _report_protocol_error(
        self, connection: HostConnection, error: ProtocolError
    ) -> None:
        connection.protocol_errors += 1
        logger.warning("호스트 에이전트 메시지 오류: %s", error.code)
        await connection.send(KIND_LINK_ERROR, LinkError(code=error.code, detail=error.detail))

    async def _on_hello(
        self, payload: HostHello, envelope: Envelope, connection: HostConnection
    ) -> None:
        is_first_hello = connection.hello is None
        connection.hello = payload
        logger.info(
            "호스트 에이전트 연결됨: 버전 %s, 운영체제 %s",
            payload.agent_version,
            payload.platform,
        )
        welcome = HostWelcome(
            server_time=datetime.now(UTC),
            heartbeat_seconds=self._heartbeat_seconds,
        )
        await connection.send(KIND_HOST_WELCOME, welcome, reply_to=envelope.id)
        if is_first_hello and self._current is connection:
            self._notify(is_connected=True)

    async def _on_ping(
        self, _payload: LinkPing, envelope: Envelope, connection: HostConnection
    ) -> None:
        await connection.send(KIND_LINK_PONG, LinkPong(), reply_to=envelope.id)

    async def _on_pong(
        self, _payload: LinkPong, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 백엔드가 보낸 ping의 답입니다. 지금은 받기만 합니다.
        return

    async def _on_error(
        self, payload: LinkError, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        logger.warning("호스트 에이전트가 오류를 알림: %s", payload.code)
