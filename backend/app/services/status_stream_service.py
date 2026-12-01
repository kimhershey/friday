"""
@file status_stream_service.py
@description service 계층(SVC-VOICE-07) — 상태와 소리 크기 측정값을 묶어 구독자에게 전달합니다.
@module backend.app.services.status_stream_service

구독자마다 사건 이름별로 가장 새 값 하나만 들고 있습니다. 측정값은 초당 30번 오지만
받는 쪽이 느리면 지난 값을 버리고 새 값만 보내므로, 쌓이는 것이 없습니다.
"""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True)
class StatusEvent:
    """
    구독자에게 보내는 사건 하나.

    @param name: 사건 이름
    @param payload: 내용
    """

    name: str
    payload: BaseModel


class _Mailbox:
    """구독자 하나의 우편함. 사건 이름마다 가장 새 값만 남깁니다."""

    def __init__(self, initial: dict[str, BaseModel]) -> None:
        self._pending: dict[str, BaseModel] = dict(initial)
        self._arrived = asyncio.Event()
        if self._pending:
            self._arrived.set()

    def wake(self) -> None:
        """기다리는 쪽을 깨웁니다. 서비스가 닫혔음을 알릴 때 씁니다."""
        self._arrived.set()

    def put(self, name: str, payload: BaseModel) -> None:
        # 같은 이름의 지난 값은 버리고, 새 값을 맨 뒤에 둡니다.
        self._pending.pop(name, None)
        self._pending[name] = payload
        self._arrived.set()

    async def take(self, timeout_seconds: float) -> list[StatusEvent]:
        """새 값이 올 때까지 기다렸다가 모두 꺼냅니다. 시간 안에 오지 않으면 빈 목록을 냅니다."""
        try:
            await asyncio.wait_for(self._arrived.wait(), timeout_seconds)
        except TimeoutError:
            return []
        pending = self._pending
        self._pending = {}
        self._arrived.clear()
        return [StatusEvent(name=name, payload=payload) for name, payload in pending.items()]


class StatusStreamService:
    """상태 전달 서비스. 값을 내는 쪽은 `publish`만, 받는 쪽은 `subscribe`만 씁니다."""

    def __init__(self) -> None:
        # 새 구독자에게 처음에 알려 줄, 이름별 지금 값.
        self._current: dict[str, BaseModel] = {}
        self._mailboxes: set[_Mailbox] = set()
        self._is_closed = False

    @property
    def subscriber_count(self) -> int:
        """지금 붙어 있는 구독자의 수."""
        return len(self._mailboxes)

    def publish(self, name: str, payload: BaseModel, *, keep: bool) -> None:
        """
        사건 하나를 모든 구독자에게 보냅니다.

        @param name: 사건 이름
        @param payload: 내용
        @param keep: True면 지금 값으로 남겨, 나중에 붙는 구독자도 처음에 받게 합니다.
            측정값처럼 금방 낡는 값은 False로 보냅니다.
        """
        if keep:
            self._current[name] = payload
        for mailbox in self._mailboxes:
            mailbox.put(name, payload)

    def close(self) -> None:
        """
        모든 구독을 끝냅니다. 백엔드가 내려갈 때 부릅니다.

        상태 스트림은 끝이 없는 연결이라, 닫아 주지 않으면 서버가 그 연결을 기다리느라 늦게 내려갑니다.
        """
        self._is_closed = True
        for mailbox in self._mailboxes:
            mailbox.wake()

    async def subscribe(self, *, heartbeat_seconds: float) -> AsyncGenerator[StatusEvent | None]:
        """
        사건을 받는 대로 내줍니다. 처음에는 남겨 둔 지금 값들을 내줍니다. 서비스가 닫히면 끝납니다.

        @param heartbeat_seconds: 이 시간 동안 사건이 없으면 None을 한 번 내줍니다.
            받는 쪽은 이것으로 연결이 살아 있음을 알립니다.
        """
        mailbox = _Mailbox(self._current)
        self._mailboxes.add(mailbox)
        try:
            while True:
                # 닫힌 뒤에는 기다리지 않고 끝냅니다. 기다리던 중에 닫혀도 깨어나 끝냅니다.
                events = [] if self._is_closed else await mailbox.take(heartbeat_seconds)
                if self._is_closed:
                    return
                if not events:
                    yield None
                    continue
                for event in events:
                    yield event
        finally:
            self._mailboxes.discard(mailbox)
