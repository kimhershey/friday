"""
@file test_web_ready.py
@description 표시 창 관리(HST-STAT-04) — 웹 서버가 떴는지 물어보는 어댑터를 이 PC 안의 작은 서버로 확인합니다.
@module agent.tests.test_web_ready
"""

import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agent.status.web_ready import is_web_ready

_READY_PATH = "/api/health/live"


class _Handler(BaseHTTPRequestHandler):
    """준비 주소에만 200으로 답하는 가짜 웹 서버."""

    def do_GET(self) -> None:
        self.send_response(200 if self.path == _READY_PATH else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - 부모의 이름을 따릅니다.
        """시험 출력에 접속 기록을 남기지 않습니다."""


@pytest.fixture
def base_url() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


def test_a_running_web_server_is_ready(base_url: str) -> None:
    assert is_web_ready(f"{base_url}{_READY_PATH}")


def test_an_error_answer_is_not_ready(base_url: str) -> None:
    assert not is_web_ready(f"{base_url}/missing")


def test_a_server_that_is_not_up_is_not_ready() -> None:
    # 잠깐 잡았다 놓은 포트에는 아무도 듣고 있지 않습니다.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    assert not is_web_ready(f"http://127.0.0.1:{port}{_READY_PATH}", timeout_seconds=0.5)


@pytest.mark.parametrize("url", ["https://127.0.0.1:3000/api/health/live", "file:///etc/hosts", ""])
def test_only_plain_http_addresses_are_asked(url: str) -> None:
    assert not is_web_ready(url)
