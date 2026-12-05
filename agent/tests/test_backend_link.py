"""
@file test_backend_link.py
@description 호스트 에이전트의 백엔드 연결(HST-LINK-01)이 자기소개, ping, 다시 잇기를 하는지 확인합니다.
@module agent.tests.test_backend_link
"""

import asyncio
import platform
import sys
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel

from agent.link.backend_link import BackendLink
from agent.link.ports import LinkChannel, LinkClosedError, LinkConnector
from shared.protocol.envelope import PROTOCOL_VERSION, Envelope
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
    LinkPing,
)

_TOKEN = "t" * 43


def _welcome() -> HostWelcome:
    """백엔드가 자기소개를 받아들였다는 답을 만듭니다."""
    return HostWelcome(heartbeat_seconds=30.0, server_time=datetime.now(UTC))


class _FakeChannel(LinkChannel):
    """백엔드 역할을 테스트가 대신하는 가짜 연결."""

    def __init__(self) -> None:
        self.sent: list[Envelope] = []
        self._incoming: asyncio.Queue[str | None] = asyncio.Queue()

    async def receive_text(self) -> str:
        message = await self._incoming.get()
        if message is None:
            raise LinkClosedError
        return message

    async def send_text(self, text: str) -> None:
        self.sent.append(Envelope.decode(text))

    def deliver(self, kind: str, payload: BaseModel) -> Envelope:
        """백엔드가 보낸 것처럼 메시지 하나를 넣습니다."""
        envelope = Envelope.wrap(kind, payload)
        self._incoming.put_nowait(envelope.encode())
        return envelope

    def deliver_raw(self, text: str) -> None:
        self._incoming.put_nowait(text)

    def close(self) -> None:
        """백엔드가 연결을 끊은 상황을 만듭니다."""
        self._incoming.put_nowait(None)

    def sent_kinds(self) -> list[str]:
        return [envelope.kind for envelope in self.sent]


class _FakeConnector(LinkConnector):
    """연결 요청을 기억하고 가짜 연결을 내주는 연결기."""

    def __init__(self) -> None:
        self.channels: list[_FakeChannel] = []
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.refuse_count = 0

    @asynccontextmanager
    async def connect(self, url: str, headers: Mapping[str, str]) -> AsyncIterator[LinkChannel]:
        self.requests.append((url, dict(headers)))
        if self.refuse_count > 0:
            self.refuse_count -= 1
            raise LinkClosedError
        channel = _FakeChannel()
        self.channels.append(channel)
        yield channel


async def _until(condition: Callable[[], bool], timeout_seconds: float = 2.0) -> None:
    """조건이 참이 될 때까지 짧게 기다립니다."""
    async with asyncio.timeout(timeout_seconds):
        while not condition():
            await asyncio.sleep(0.005)


class _Harness:
    """연결과 가짜 연결기를 한데 묶은 테스트 도구."""

    def __init__(self, *, heartbeat_seconds: float = 60.0) -> None:
        self.connector = _FakeConnector()
        self.link = BackendLink(
            self.connector,
            "ws://127.0.0.1:8000",
            _TOKEN,
            heartbeat_seconds=heartbeat_seconds,
            reconnect_min_seconds=0.01,
            reconnect_max_seconds=0.04,
            capabilities=["link"],
        )
        self.stop_event = asyncio.Event()

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        task = asyncio.create_task(self.link.run(self.stop_event))
        try:
            yield
        finally:
            self.stop_event.set()
            await asyncio.wait_for(task, timeout=2.0)

    async def channel(self, index: int) -> _FakeChannel:
        await _until(lambda: len(self.connector.channels) > index)
        return self.connector.channels[index]


async def test_sends_hello_with_service_token() -> None:
    harness = _Harness()

    async with harness.running():
        channel = await harness.channel(0)
        await _until(lambda: len(channel.sent) == 1)

        url, headers = harness.connector.requests[0]
        assert url == f"ws://127.0.0.1:8000{HOST_LINK_PATH}"
        assert headers == {"Authorization": f"Bearer {_TOKEN}"}

        hello = channel.sent[0]
        assert hello.kind == KIND_HOST_HELLO
        assert hello.version == PROTOCOL_VERSION
        introduction = HostHello.model_validate(hello.payload)
        assert introduction.capabilities == ["link"]
        # 첫 설정의 점검이 Windows 11인지 가리도록 운영체제의 판 번호도 알립니다.
        assert introduction.platform == sys.platform
        assert introduction.os_version == platform.version()[:OS_VERSION_MAX_CHARACTERS]
        assert not harness.link.is_connected


async def test_becomes_connected_after_welcome() -> None:
    harness = _Harness()

    async with harness.running():
        channel = await harness.channel(0)
        channel.deliver(KIND_HOST_WELCOME, _welcome())

        await _until(lambda: harness.link.is_connected)

    assert not harness.link.is_connected


async def test_answers_ping_with_pong() -> None:
    harness = _Harness()

    async with harness.running():
        channel = await harness.channel(0)
        ping = channel.deliver(KIND_LINK_PING, LinkPing())

        await _until(lambda: KIND_LINK_PONG in channel.sent_kinds())
        pong = next(envelope for envelope in channel.sent if envelope.kind == KIND_LINK_PONG)
        assert pong.reply_to == ping.id


async def test_sends_ping_periodically() -> None:
    harness = _Harness(heartbeat_seconds=0.02)

    async with harness.running():
        channel = await harness.channel(0)

        await _until(lambda: channel.sent_kinds().count(KIND_LINK_PING) >= 2)


async def test_reports_unknown_message_and_keeps_connection() -> None:
    harness = _Harness()

    async with harness.running():
        channel = await harness.channel(0)
        channel.deliver_raw('{"kind":"future.feature","version":1,"id":"x","payload":{}}')
        channel.deliver_raw("이건 JSON이 아닙니다")

        await _until(lambda: channel.sent_kinds().count(KIND_LINK_ERROR) == 2)

        # 오류를 알린 뒤에도 같은 연결을 계속 씁니다.
        channel.deliver(KIND_HOST_WELCOME, _welcome())
        await _until(lambda: harness.link.is_connected)
        assert len(harness.connector.channels) == 1


async def test_reconnects_after_backend_closes() -> None:
    harness = _Harness()

    async with harness.running():
        first = await harness.channel(0)
        first.deliver(KIND_HOST_WELCOME, _welcome())
        await _until(lambda: harness.link.is_connected)

        first.close()

        second = await harness.channel(1)
        await _until(lambda: second.sent_kinds() == [KIND_HOST_HELLO])
        assert not harness.link.is_connected


async def test_keeps_trying_while_backend_is_down() -> None:
    harness = _Harness()
    harness.connector.refuse_count = 3

    async with harness.running():
        channel = await harness.channel(0)
        await _until(lambda: channel.sent_kinds() == [KIND_HOST_HELLO])

    assert len(harness.connector.requests) == 4


async def test_send_without_connection_fails() -> None:
    harness = _Harness()

    with pytest.raises(LinkClosedError):
        await harness.link.send(KIND_LINK_PING, LinkPing())


async def test_other_features_can_register_their_own_kinds() -> None:
    """다른 기능이 자기 메시지 종류를 등록만으로 더할 수 있는지 확인합니다(PRE-04)."""

    class _Notice(BaseModel):
        text: str

    received: list[str] = []

    async def _on_notice(payload: _Notice, _envelope: Envelope, _channel: LinkChannel) -> None:
        received.append(payload.text)

    harness = _Harness()
    harness.link.router.register("test.notice", _Notice, _on_notice)

    async with harness.running():
        channel = await harness.channel(0)
        channel.deliver("test.notice", _Notice(text="안녕"))

        await _until(lambda: received == ["안녕"])
