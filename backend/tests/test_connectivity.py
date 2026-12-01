"""
@file test_connectivity.py
@description 인터넷 연결 상태를 기억하는 서비스와, 접속만 해 보는 탐침을 확인합니다(WB-04).
@module backend.tests.test_connectivity
"""

import asyncio

from backend.app.adapters.tcp_internet_probe import TcpInternetProbe
from backend.app.schemas.health import InternetState
from backend.app.services.connectivity_service import ConnectivityService


class _Probe:
    """정해 둔 답을 하고, 물은 횟수를 세는 시험용 탐침."""

    def __init__(self, *answers: bool) -> None:
        self._answers = list(answers)
        self.asked = 0
        self.hold: asyncio.Event | None = None

    async def is_reachable(self) -> bool:
        self.asked += 1
        if self.hold is not None:
            await self.hold.wait()
        return self._answers.pop(0)


class _Clock:
    """손으로 돌리는 시계."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


async def test_state_is_answered_at_once_and_checked_in_the_background() -> None:
    probe = _Probe(True)
    probe.hold = asyncio.Event()
    service = ConnectivityService(probe=probe, check_seconds=60)

    # 탐침이 답하기 전에도 묻는 쪽은 기다리지 않습니다. 여러 번 물어도 한 번만 알아봅니다.
    assert service.current() is InternetState.UNKNOWN
    await asyncio.sleep(0)
    assert service.current() is InternetState.UNKNOWN
    probe.hold.set()
    await service.drain()

    assert service.current() is InternetState.ONLINE
    assert probe.asked == 1


async def test_state_is_checked_again_only_after_the_interval() -> None:
    probe = _Probe(True, False)
    clock = _Clock()
    service = ConnectivityService(probe=probe, check_seconds=60, clock=clock)
    service.current()
    await service.drain()

    clock.now += 59
    assert service.current() is InternetState.ONLINE
    await service.drain()
    assert probe.asked == 1

    clock.now += 1
    # 다시 알아보는 동안에는 마지막으로 안 상태를 답합니다.
    assert service.current() is InternetState.ONLINE
    await service.drain()
    assert service.current() is InternetState.OFFLINE
    assert probe.asked == 2


async def test_what_the_web_tools_saw_is_reflected_at_once() -> None:
    probe = _Probe()
    clock = _Clock()
    service = ConnectivityService(probe=probe, check_seconds=60, clock=clock)

    service.note(is_online=False)
    assert service.current() is InternetState.OFFLINE
    service.note(is_online=True)
    assert service.current() is InternetState.ONLINE

    # 방금 써 본 결과가 있으면 따로 알아보지 않습니다.
    assert probe.asked == 0


async def test_zero_interval_never_goes_out_to_check() -> None:
    probe = _Probe()
    service = ConnectivityService(probe=probe, check_seconds=0)

    assert service.current() is InternetState.UNKNOWN
    await service.drain()

    assert probe.asked == 0


async def test_closing_gives_up_a_check_in_progress() -> None:
    probe = _Probe(True)
    probe.hold = asyncio.Event()
    service = ConnectivityService(probe=probe, check_seconds=60)
    service.current()
    await asyncio.sleep(0)

    await service.aclose()

    assert service.current() is InternetState.UNKNOWN


async def test_probe_connects_to_the_address_and_sends_nothing() -> None:
    received: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.append(await reader.read())
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    probe = TcpInternetProbe(url=f"http://127.0.0.1:{port}/html/?q={{query}}", timeout_seconds=3)

    async with server:
        assert await probe.is_reachable()
        await asyncio.sleep(0.05)

    assert received == [b""]


async def test_probe_reports_an_address_it_cannot_reach() -> None:
    server = await asyncio.start_server(lambda _reader, _writer: None, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()

    assert not await TcpInternetProbe(
        url=f"http://127.0.0.1:{port}/", timeout_seconds=3
    ).is_reachable()
    assert not await TcpInternetProbe(url="https:///nohost", timeout_seconds=3).is_reachable()
