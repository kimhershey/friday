"""
@file ports.py
@description 연결(HST-LINK) — 연결 하나와 연결을 여는 방법의 약속입니다.
@module agent.link.ports
"""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Protocol


class LinkClosedError(Exception):
    """상대가 연결을 닫았거나 연결하지 못했을 때의 오류."""


class LinkChannel(Protocol):
    """열려 있는 양방향 연결 하나."""

    async def receive_text(self) -> str:
        """
        메시지 하나를 받습니다.

        @returns: 받은 JSON 글
        @raises LinkClosedError: 연결이 닫혔을 때
        """
        ...

    async def send_text(self, text: str) -> None:
        """
        메시지 하나를 보냅니다.

        @param text: 보낼 JSON 글
        @raises LinkClosedError: 연결이 닫혔을 때
        """
        ...


class LinkConnector(Protocol):
    """연결을 여는 방법. 구현은 어댑터가 맡습니다."""

    def connect(
        self, url: str, headers: Mapping[str, str]
    ) -> AbstractAsyncContextManager[LinkChannel]:
        """
        연결을 엽니다. 블록을 벗어나면 닫습니다.

        @param url: 연결할 주소
        @param headers: 연결 요청에 실을 머리말(서비스 토큰 포함)
        @returns: 열린 연결을 내주는 컨텍스트 관리자
        @raises LinkClosedError: 연결하지 못했을 때
        """
        ...
