"""
@file guarded_http_proxy.py
@description adapter 계층(SVC-BLT-13) — 웹을 읽는 Chrome의 모든 접속이 거쳐 가는 이 PC 안의 프록시입니다. 내부 주소로 가는 접속을 끊습니다.
@module backend.app.adapters.guarded_http_proxy

페이지를 여는 요청뿐 아니라 넘겨 보내기, 페이지 안의 스크립트가 내는 요청, 웹소켓까지 모두 여기를 지납니다.
접속할 때마다 주소 문지기에 묻고, 문지기가 확인한 바로 그 IP로 접속합니다.
"""

import asyncio
import contextlib
import errno
import logging
from urllib.parse import urlsplit

from backend.app.ports.web_browser import (
    WebBlockedError,
    WebBrowserError,
    WebHostNotFoundError,
    WebOfflineError,
)
from backend.app.services.web_address_guard import WebAddressGuard

logger = logging.getLogger(__name__)

_LOOPBACK = "127.0.0.1"
_HEAD_END = b"\r\n\r\n"
# 요청의 머리말을 받는 최대 크기와 기다리는 시간(초).
_MAX_HEAD_BYTES = 64 * 1024
_HEAD_TIMEOUT_SECONDS = 30.0
_COPY_BYTES = 64 * 1024
_HTTP_PORT = 80
_CONNECT = "CONNECT"
# 프록시에만 뜻이 있어 사이트로 넘기지 않는 머리말.
_HOP_HEADERS = frozenset({"proxy-connection", "proxy-authorization", "connection", "keep-alive"})
# 인터넷에 닿는 길이 없음을 뜻하는 오류 번호.
_OFFLINE_ERRNOS = frozenset({errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN})

_FORBIDDEN = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
_BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
_BAD_REQUEST = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
_ESTABLISHED = b"HTTP/1.1 200 Connection Established\r\n\r\n"

_UNREACHABLE = "사이트에 접속하지 못했습니다."


def _split_host_port(target: str, default_port: int) -> tuple[str, int]:
    """ "host:port" 꼴의 글을 호스트와 포트로 가릅니다. IPv6 주소의 대괄호를 벗깁니다."""
    parts = urlsplit(f"//{target}")
    return (parts.hostname or "", parts.port or default_port)


class GuardedHttpProxy:
    """주소 문지기를 거쳐서만 밖으로 이어 주는 HTTP 프록시."""

    def __init__(self, guard: WebAddressGuard, *, connect_timeout_seconds: float) -> None:
        """
        @param guard: 가도 되는 주소인지 확인하고 접속할 IP를 정하는 문지기
        @param connect_timeout_seconds: 사이트에 접속하는 시간 제한(초)
        """
        self._guard = guard
        self._connect_timeout = connect_timeout_seconds
        self._server: asyncio.Server | None = None
        self._failures: dict[str, WebBrowserError] = {}
        self._connections: set[asyncio.Task[None]] = set()

    async def start(self) -> str:
        """
        프록시를 이 PC 안에서만 받는 빈 포트에 띄웁니다.

        @returns: 브라우저에 알려 줄 프록시의 주소
        """
        if self._server is None:
            self._server = await asyncio.start_server(self._accept, _LOOPBACK, 0)
        port: int = self._server.sockets[0].getsockname()[1]
        return f"http://{_LOOPBACK}:{port}"

    def failure_of(self, host: str) -> WebBrowserError | None:
        """
        이 호스트로 가는 마지막 접속이 왜 이어지지 않았는지 내줍니다.

        @param host: 호스트 이름
        @returns: 막았거나 접속하지 못한 까닭. 마지막 접속이 이어졌으면 None
        """
        return self._failures.get(host.lower())

    async def aclose(self) -> None:
        """프록시를 닫고, 이어 주던 접속을 모두 끊습니다."""
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        for task in list(self._connections):
            task.cancel()
        if self._connections:
            await asyncio.gather(*self._connections, return_exceptions=True)

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """접속 하나를 맡아, 끝나면 닫습니다."""
        task = asyncio.current_task()
        if task is not None:
            self._connections.add(task)
        try:
            await self._serve(reader, writer)
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            # 상대가 끊었거나 요청이 깨진 경우입니다. 더 할 일이 없습니다.
            pass
        finally:
            if task is not None:
                self._connections.discard(task)
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """요청의 머리말을 읽고, 문지기가 허락한 곳으로만 이어 줍니다."""
        # 1. 머리말을 읽어 어디로 가려는지 알아냅니다.
        async with asyncio.timeout(_HEAD_TIMEOUT_SECONDS):
            head = await reader.readuntil(_HEAD_END)
        if len(head) > _MAX_HEAD_BYTES:
            writer.write(_BAD_REQUEST)
            return
        lines = head[: -len(_HEAD_END)].decode("latin-1").split("\r\n")
        pieces = lines[0].split(" ")
        if len(pieces) != 3:
            writer.write(_BAD_REQUEST)
            return
        method, target, version = pieces
        is_tunnel = method.upper() == _CONNECT
        if is_tunnel:
            host, port = _split_host_port(target, default_port=443)
            forwarded = b""
        else:
            parts = urlsplit(target)
            if parts.scheme.lower() != "http":
                writer.write(_BAD_REQUEST)
                return
            host, port = (parts.hostname or "", parts.port or _HTTP_PORT)
            forwarded = _origin_request(method, parts.path, parts.query, version, lines[1:])
        host = host.lower()

        # 2. 문지기에 묻고, 확인한 주소로 접속합니다.
        try:
            address = await self._guard.connect_address(host)
        except WebBlockedError as error:
            self._failures[host] = error
            logger.info("내부 주소로 가는 접속을 막았습니다: %s", host)
            writer.write(_FORBIDDEN)
            return
        except WebHostNotFoundError as error:
            self._failures[host] = error
            writer.write(_BAD_GATEWAY)
            return
        try:
            async with asyncio.timeout(self._connect_timeout):
                upstream_reader, upstream_writer = await asyncio.open_connection(address, port)
        except (OSError, TimeoutError) as error:
            is_offline = isinstance(error, OSError) and error.errno in _OFFLINE_ERRNOS
            failure = WebOfflineError(_UNREACHABLE) if is_offline else WebBrowserError(_UNREACHABLE)
            self._failures[host] = failure
            writer.write(_BAD_GATEWAY)
            return
        self._failures.pop(host, None)

        # 3. 양쪽을 이어 줍니다.
        try:
            if is_tunnel:
                writer.write(_ESTABLISHED)
                await writer.drain()
            else:
                upstream_writer.write(forwarded)
                await upstream_writer.drain()
            await asyncio.gather(_pipe(reader, upstream_writer), _pipe(upstream_reader, writer))
        finally:
            upstream_writer.close()
            with contextlib.suppress(OSError):
                await upstream_writer.wait_closed()


def _origin_request(
    method: str, path: str, query: str, version: str, header_lines: list[str]
) -> bytes:
    """프록시로 온 요청의 머리말을 사이트에 보낼 모양으로 바꿉니다. 응답 하나를 받고 끊게 합니다."""
    target = path or "/"
    if query:
        target = f"{target}?{query}"
    kept = [
        line for line in header_lines if line.split(":", 1)[0].strip().lower() not in _HOP_HEADERS
    ]
    lines = [f"{method} {target} {version}", *kept, "Connection: close"]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """한쪽에서 읽은 것을 다른 쪽에 그대로 씁니다. 읽는 쪽이 끝나면 쓰는 쪽도 닫습니다."""
    try:
        while True:
            chunk = await reader.read(_COPY_BYTES)
            if not chunk:
                return
            writer.write(chunk)
            await writer.drain()
    except OSError:
        return
    finally:
        writer.close()
