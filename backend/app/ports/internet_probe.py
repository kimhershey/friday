"""
@file internet_probe.py
@description port — 인터넷에 닿는지 알아보는 쪽의 인터페이스입니다(WB-04).
@module backend.app.ports.internet_probe
"""

from typing import Protocol


class InternetProbe(Protocol):
    """인터넷에 닿는지 한 번 알아보는 쪽의 인터페이스."""

    async def is_reachable(self) -> bool:
        """
        지금 인터넷에 닿는지 알아봅니다. 예외를 내지 않습니다.

        @returns: 닿으면 True
        """
        ...
