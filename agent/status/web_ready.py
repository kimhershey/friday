"""
@file web_ready.py
@description 표시 창 관리(HST-STAT-04) — 웹 서버가 떴는지 물어보는 어댑터입니다.
@module agent.status.web_ready

창은 화면의 주소를 한 번만 엽니다. 웹 서버가 뜨기 전에 열면 오류 화면이 그대로 남으므로,
표시 창 프로세스는 창을 새로 만들기 전에 여기로 확인합니다. 이 PC 안의 웹 서버만 물어봅니다.
"""

import http.client
import logging
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

_OK_STATUS = 200
_DEFAULT_TIMEOUT_SECONDS = 1.0


def is_web_ready(url: str, *, timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS) -> bool:
    """
    웹 서버가 떴는지 물어봅니다. 프록시를 거치지 않고 바로 붙습니다.

    @param url: 물어볼 주소(http). 호스트 에이전트가 설정에서 만든 주소입니다.
    @param timeout_seconds: 기다리는 시간(초)
    @returns: 200으로 답하면 True. 붙지 못하거나 주소가 http가 아니면 False
    """
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname is None:
        return False
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout_seconds)
    try:
        connection.request("GET", parts.path or "/")
        return connection.getresponse().status == _OK_STATUS
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()
