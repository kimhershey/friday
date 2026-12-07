"""
@file backend_link.py
@description 연결(HST-LINK-01) — 백엔드와의 양방향 연결(IF-03)을 맺고 끊기면 다시 잇습니다.
@module agent.link.backend_link

연결마다 수신 처리기를 등록하는 구조입니다(PRE-04). 음성, 명령, 상태 메시지의 처리기는
해당 구현 단계에서 `router`에 등록합니다.
"""

import asyncio
import logging
import platform
import sys

from pydantic import BaseModel

import agent
from agent.link.ports import LinkChannel, LinkClosedError, LinkConnector
from shared.protocol.envelope import Envelope, ProtocolError
from shared.protocol.host_link import (
    HOST_LINK_PATH,
    KIND_HOST_HELLO,
    KIND_HOST_WELCOME,
    KIND_LINK_ERROR,
    KIND_LINK_PING,
    KIND_LINK_PONG,
    OS_VERSION_MAX_CHARACTERS,
    HostHello,
    HostWelcome,
    LinkError,
    LinkPing,
    LinkPong,
)
from shared.protocol.router import MessageRouter
from shared.protocol.service_token import AUTHORIZATION_HEADER, build_authorization_value

logger = logging.getLogger(__name__)


class BackendLink:
    """호스트 에이전트 쪽에서 본 백엔드 연결."""

    def __init__(
        self,
        connector: LinkConnector,
        ws_base_url: str,
        service_token: str,
        *,
        heartbeat_seconds: float,
        reconnect_min_seconds: float,
        reconnect_max_seconds: float,
        capabilities: list[str] | None = None,
    ) -> None:
        """
        @param connector: 연결을 여는 구현
        @param ws_base_url: 백엔드의 양방향 연결 기준 주소
        @param service_token: IF-03의 서비스 토큰
        @param heartbeat_seconds: 백엔드가 간격을 알려 주기 전까지 쓸 ping 간격
        @param reconnect_min_seconds: 다시 잇기 전에 기다리는 가장 짧은 시간
        @param reconnect_max_seconds: 다시 잇기 전에 기다리는 가장 긴 시간
        @param capabilities: 이 호스트 에이전트가 수행할 수 있는 기능 이름 목록
        """
        self._connector = connector
        self._url = f"{ws_base_url}{HOST_LINK_PATH}"
        self._headers = {AUTHORIZATION_HEADER: build_authorization_value(service_token)}
        self._heartbeat_seconds = heartbeat_seconds
        self._reconnect_min_seconds = reconnect_min_seconds
        self._reconnect_max_seconds = reconnect_max_seconds
        self._capabilities = capabilities or []
        self._channel: LinkChannel | None = None
        self._welcomed = asyncio.Event()

        self._router: MessageRouter[LinkChannel] = MessageRouter()
        self._router.register(KIND_HOST_WELCOME, HostWelcome, self._on_welcome)
        self._router.register(KIND_LINK_PING, LinkPing, self._on_ping)
        self._router.register(KIND_LINK_PONG, LinkPong, self._on_pong)
        self._router.register(KIND_LINK_ERROR, LinkError, self._on_error)

    @property
    def router(self) -> MessageRouter[LinkChannel]:
        """수신 처리기 등록부. 다른 기능이 자기 메시지 종류를 여기에 등록합니다."""
        return self._router

    @property
    def is_connected(self) -> bool:
        """백엔드가 자기소개를 받아들인 상태인지."""
        return self._welcomed.is_set()

    async def send(self, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> None:
        """
        백엔드로 메시지 하나를 보냅니다.

        @param kind: 메시지 종류
        @param payload: 내용 모델
        @param reply_to: 답하는 요청의 식별 값
        @raises LinkClosedError: 연결이 없을 때
        """
        channel = self._channel
        if channel is None:
            raise LinkClosedError
        await channel.send_text(Envelope.wrap(kind, payload, reply_to=reply_to).encode())

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 연결을 유지합니다. 끊기면 간격을 늘려 가며 다시 잇습니다.

        @param stop_event: 켜지면 연결을 닫고 돌아옵니다.
        """
        delay_seconds = self._reconnect_min_seconds
        while not stop_event.is_set():
            try:
                await self._run_session(stop_event)
                delay_seconds = self._reconnect_min_seconds
            except LinkClosedError:
                # 한 번이라도 붙었다가 끊긴 것이면 곧바로 다시 잇습니다.
                if self._welcomed.is_set():
                    delay_seconds = self._reconnect_min_seconds
                logger.info("백엔드 연결이 끊겼습니다. %.1f초 뒤 다시 잇습니다.", delay_seconds)
            finally:
                self._channel = None
                self._welcomed.clear()

            if await _wait_or_stop(stop_event, delay_seconds):
                return
            delay_seconds = min(self._reconnect_max_seconds, delay_seconds * 2)

    async def _run_session(self, stop_event: asyncio.Event) -> None:
        """연결 하나를 열고 닫힐 때까지 메시지를 주고받습니다."""
        async with self._connector.connect(self._url, self._headers) as channel:
            self._channel = channel

            # 1) 자기소개를 보냅니다.
            hello = HostHello(
                agent_version=agent.__version__,
                platform=sys.platform,
                os_version=platform.version()[:OS_VERSION_MAX_CHARACTERS],
                capabilities=self._capabilities,
            )
            await self.send(KIND_HOST_HELLO, hello)

            # 2) 받기, ping 보내기, 멈춤 신호 기다리기를 함께 돌리고 하나가 끝나면 모두 정리합니다.
            tasks = [
                asyncio.create_task(self._receive_loop(channel)),
                asyncio.create_task(self._heartbeat_loop()),
                asyncio.create_task(stop_event.wait()),
            ]
            try:
                done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

            for task in done:
                error = task.exception()
                if error is not None:
                    raise error

    async def _receive_loop(self, channel: LinkChannel) -> None:
        while True:
            raw = await channel.receive_text()
            try:
                envelope = Envelope.decode(raw)
                await self._router.dispatch(envelope, channel)
            except ProtocolError as error:
                logger.warning("백엔드 메시지 오류: %s", error.code)
                await self.send(KIND_LINK_ERROR, LinkError(code=error.code, detail=error.detail))

    async def _heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_seconds)
            await self.send(KIND_LINK_PING, LinkPing())

    async def _on_welcome(
        self, payload: HostWelcome, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        self._heartbeat_seconds = payload.heartbeat_seconds
        self._welcomed.set()
        logger.info("백엔드에 연결됨")

    async def _on_ping(self, _payload: LinkPing, envelope: Envelope, _channel: LinkChannel) -> None:
        await self.send(KIND_LINK_PONG, LinkPong(), reply_to=envelope.id)

    async def _on_pong(
        self, _payload: LinkPong, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        # 보낸 ping의 답입니다. 연결이 살아 있다는 뜻이라 따로 할 일은 없습니다.
        return

    async def _on_error(
        self, payload: LinkError, _envelope: Envelope, _channel: LinkChannel
    ) -> None:
        logger.warning("백엔드가 오류를 알림: %s", payload.code)


async def _wait_or_stop(stop_event: asyncio.Event, delay_seconds: float) -> bool:
    """
    정해진 시간만큼 기다리되 멈춤 신호가 오면 바로 돌아옵니다.

    @param stop_event: 멈춤 신호
    @param delay_seconds: 기다릴 시간
    @returns: 멈춤 신호가 왔으면 True
    """
    try:
        async with asyncio.timeout(delay_seconds):
            await stop_event.wait()
    except TimeoutError:
        return False
    return True
