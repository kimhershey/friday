"""
@file web_address_guard.py
@description service 계층(SVC-BLT-09) — 웹 도구가 가도 되는 주소인지 확인합니다. PC 내부 주소와 사설 대역을 막습니다.
@module backend.app.services.web_address_guard

웹 페이지나 모델이 건넨 주소로 이 PC나 집 안의 장치(공유기 관리 화면, 추론 서버 등)를 읽어 내는 일을 막습니다.
설정에서 허용한 내부 주소만 예외입니다.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

from backend.app.ports.web_browser import WebBlockedError, WebHostNotFoundError

_ALLOWED_SCHEMES = frozenset({"http", "https"})

_BAD_SCHEME = "http나 https 주소만 열 수 있습니다."
_NO_HOST = "주소에 사이트 이름이 없습니다."
_INTERNAL = "이 PC 안이나 내부 네트워크의 주소는 열 수 없습니다: {host}"
_NOT_FOUND = "사이트의 이름을 찾지 못했습니다: {host}"

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# 호스트 이름을 IP 주소로 바꾸는 함수. 찾지 못하면 빈 목록을 냅니다.
HostResolver = Callable[[str], Awaitable[tuple[IpAddress, ...]]]


async def resolve_host(host: str) -> tuple[IpAddress, ...]:
    """
    호스트 이름의 IP 주소를 찾습니다.

    @param host: 호스트 이름
    @returns: 찾은 주소. 찾지 못하면 빈 목록
    """
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return ()
    return tuple(ipaddress.ip_address(info[4][0]) for info in infos)


def is_internal_address(address: IpAddress) -> bool:
    """
    PC 내부나 내부 네트워크의 주소인지 봅니다.

    @param address: 확인할 IP 주소
    @returns: 루프백, 사설 대역, 링크 로컬, 예약된 주소면 True
    """
    # IPv4를 IPv6으로 감싼 주소는 안의 IPv4로 판단합니다.
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return not address.is_global


def _literal_address(host: str) -> IpAddress | None:
    """호스트가 IP 주소로 적혀 있으면 그 주소를 내줍니다."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


class WebAddressGuard:
    """웹 도구가 가도 되는 주소인지 확인하는 문지기."""

    def __init__(
        self, *, allowed_internal_hosts: Iterable[str], resolver: HostResolver = resolve_host
    ) -> None:
        """
        @param allowed_internal_hosts: 접속을 허용하는 내부 주소(호스트 이름이나 IP)
        @param resolver: 호스트 이름을 IP 주소로 바꾸는 함수
        """
        self._allowed = frozenset(host.strip().lower() for host in allowed_internal_hosts)
        self._resolver = resolver

    async def check(self, url: str) -> None:
        """
        가도 되는 주소인지 확인합니다.

        @param url: 확인할 주소
        @raises WebBlockedError: http와 https가 아니거나, PC 내부 주소나 사설 대역일 때
        """
        parts = urlsplit(url)
        if parts.scheme.lower() not in _ALLOWED_SCHEMES:
            raise WebBlockedError(_BAD_SCHEME)
        host = (parts.hostname or "").lower()
        if not host:
            raise WebBlockedError(_NO_HOST)
        if host in self._allowed:
            return

        # IP 주소로 적힌 주소는 바로 판단하고, 이름이면 주소를 찾아 모두 확인합니다.
        literal = _literal_address(host)
        addresses = (literal,) if literal is not None else await self._resolver(host)
        if any(is_internal_address(address) for address in addresses):
            raise WebBlockedError(_INTERNAL.format(host=host))

    async def connect_address(self, host: str) -> str:
        """
        이 호스트에 접속할 때 쓸 주소를 정합니다. 확인한 바로 그 IP로 접속하게 해,
        확인한 뒤에 이름이 다른 주소로 바뀌는 속임수를 막습니다.

        @param host: 접속하려는 호스트 이름이나 IP
        @returns: 접속할 주소. 허용한 내부 주소는 받은 이름 그대로입니다.
        @raises WebBlockedError: PC 내부 주소나 사설 대역일 때
        @raises WebHostNotFoundError: 이름의 주소를 찾지 못했을 때
        """
        name = host.strip().lower()
        if name in self._allowed:
            return name
        literal = _literal_address(name)
        addresses = (literal,) if literal is not None else await self._resolver(name)
        if not addresses:
            raise WebHostNotFoundError(_NOT_FOUND.format(host=name))
        if any(is_internal_address(address) for address in addresses):
            raise WebBlockedError(_INTERNAL.format(host=name))
        return str(addresses[0])
