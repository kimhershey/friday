"""
@file tcp_internet_probe.py
@description adapter 계층 — 검색 엔진의 주소에 접속만 해 보아 인터넷에 닿는지 알아봅니다(WB-04).
@module backend.app.adapters.tcp_internet_probe

접속이 맺어지는지만 보고 바로 끊습니다. 아무 내용도 보내지 않습니다.
"""

import asyncio
import contextlib
from urllib.parse import urlsplit

_DEFAULT_PORTS = {"http": 80, "https": 443}


class TcpInternetProbe:
    """정해 둔 주소에 TCP 접속을 맺어 보는 탐침."""

    def __init__(self, *, url: str, timeout_seconds: float) -> None:
        """
        @param url: 닿는지 볼 주소. 호스트와 포트만 씁니다(설정의 검색 주소).
        @param timeout_seconds: 접속을 기다리는 시간(초)
        """
        address = urlsplit(url)
        self._host = address.hostname or ""
        self._port = address.port or _DEFAULT_PORTS.get(address.scheme, 443)
        self._timeout = timeout_seconds

    async def is_reachable(self) -> bool:
        """정해 둔 주소에 접속이 맺어지면 True를 돌려줍니다."""
        if not self._host:
            return False
        try:
            async with asyncio.timeout(self._timeout):
                _reader, writer = await asyncio.open_connection(self._host, self._port)
        except (OSError, TimeoutError):
            return False
        # 맺어진 접속은 바로 끊습니다.
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
        return True
