"""
@file voice_fakes.py
@description 음성 턴 테스트가 쓰는 시험용 호스트 에이전트 연결과 음성 인식·합성 어댑터입니다.
@module backend.tests.voice_fakes
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel

from backend.app.ports.host_link_transport import HostLinkClosedError
from backend.app.ports.speech_engines import SpeechEngineError, SynthesizedSpeech, Transcript
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    KIND_HOST_HELLO,
    KIND_HOST_WELCOME,
    KIND_LINK_PING,
    KIND_LINK_PONG,
    HostHello,
    LinkPing,
)

_WAIT_SECONDS = 5.0
SYNTHESIS_SAMPLE_RATE = 16_000
# 시험용 합성기가 글자 하나마다 만드는 소리의 크기(바이트).
BYTES_PER_CHARACTER = 320
# 만든 소리의 표본 하나의 값. 음량을 바꾸면 이 값이 달라집니다.
SAMPLE_VALUE = 1000


class FakeAgentLink:
    """
    메모리 안에서 도는 호스트 에이전트 연결. 테스트가 호스트 에이전트 노릇을 합니다.

    백엔드의 `HostConnectionService.serve`에 넘겨 쓰고, 테스트는 `send`로 메시지를 보내고
    `expect`로 백엔드가 보낸 메시지를 차례로 받습니다.
    """

    def __init__(self) -> None:
        self._to_backend: asyncio.Queue[str | None] = asyncio.Queue()
        self._from_backend: asyncio.Queue[Envelope] = asyncio.Queue()
        self.is_closed = False

    # ── 백엔드가 쓰는 쪽(HostLinkTransport) ───────────────────────

    async def receive_text(self) -> str:
        text = await self._to_backend.get()
        if text is None:
            raise HostLinkClosedError
        return text

    async def send_text(self, text: str) -> None:
        if self.is_closed:
            raise HostLinkClosedError
        self._from_backend.put_nowait(Envelope.decode(text))

    async def close(self, code: int, reason: str) -> None:
        self.disconnect()

    # ── 테스트가 쓰는 쪽 ────────────────────────────────────────

    def disconnect(self) -> None:
        """연결을 끊습니다."""
        if not self.is_closed:
            self.is_closed = True
            self._to_backend.put_nowait(None)

    async def send(self, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> None:
        """호스트 에이전트의 메시지 하나를 백엔드로 보냅니다. 요청의 답이면 그 식별 값을 적습니다."""
        self._to_backend.put_nowait(Envelope.wrap(kind, payload, reply_to=reply_to).encode())

    async def expect(self, kind: str) -> dict[str, Any]:
        """
        백엔드가 보낸 다음 메시지를 받아, 그 종류가 맞는지 확인하고 내용을 내줍니다.

        @param kind: 기대하는 메시지 종류
        """
        envelope = await self.receive()
        assert envelope.kind == kind, f"{kind}을(를) 기다렸는데 {envelope.kind}이(가) 왔습니다"
        return envelope.payload

    async def receive(self) -> Envelope:
        """백엔드가 보낸 다음 메시지를 받습니다. 한동안 오지 않으면 실패합니다."""
        return await asyncio.wait_for(self._from_backend.get(), _WAIT_SECONDS)

    async def hello(self, capabilities: tuple[str, ...] = ()) -> None:
        """자기소개를 보내고 환영 답을 받습니다. 할 수 있는 기능을 함께 알릴 수 있습니다."""
        hello = HostHello(agent_version="0.1.0", platform="win32", capabilities=list(capabilities))
        await self.send(KIND_HOST_HELLO, hello)
        await self.expect(KIND_HOST_WELCOME)

    async def sync(self) -> None:
        """앞서 보낸 메시지가 모두 처리될 때까지 기다립니다(ping의 답은 차례대로 옵니다)."""
        await self.send(KIND_LINK_PING, LinkPing())
        await self.expect(KIND_LINK_PONG)

    def pending_kinds(self) -> list[str]:
        """아직 받지 않은, 백엔드가 보낸 메시지의 종류."""
        pending: list[Envelope] = []
        while not self._from_backend.empty():
            pending.append(self._from_backend.get_nowait())
        for envelope in pending:
            self._from_backend.put_nowait(envelope)
        return [envelope.kind for envelope in pending]


class FakeRecognizer:
    """정해 둔 글을 차례로 돌려주는 시험용 음성 인식 어댑터."""

    def __init__(self) -> None:
        # 호출 순서대로 돌려줄 결과. 예외를 넣으면 그 호출에서 예외를 냅니다.
        self.results: list[Transcript | SpeechEngineError] = []
        # 호출마다 받은 소리와 표본 주파수.
        self.heard: list[tuple[bytes, int]] = []

    async def transcribe(self, audio: AsyncIterator[bytes], *, sample_rate: int) -> Transcript:
        chunks = [chunk async for chunk in audio]
        self.heard.append((b"".join(chunks), sample_rate))
        result = self.results.pop(0)
        if isinstance(result, SpeechEngineError):
            raise result
        return result

    async def aclose(self) -> None:
        return None


class FakeSynthesizer:
    """글자 수에 비례하는 길이의 소리를 만드는 시험용 음성 합성 어댑터."""

    def __init__(self) -> None:
        # 받은 글(시도한 것 모두).
        self.texts: list[str] = []
        # 받은 말하는 속도(시도한 것 모두).
        self.speeds: list[float] = []
        # 앞으로 실패할 횟수.
        self.failures_left = 0
        # 켜져 있어야 음성을 만듭니다. 꺼 두면 합성이 느린 상황을 흉내 냅니다.
        self.gate = asyncio.Event()
        self.gate.set()

    async def synthesize(self, text: str, *, speed: float = 1.0) -> SynthesizedSpeech:
        self.texts.append(text)
        self.speeds.append(speed)
        await self.gate.wait()
        if self.failures_left > 0:
            self.failures_left -= 1
            raise SpeechEngineError("시험용 실패")
        audio = SAMPLE_VALUE.to_bytes(2, "little", signed=True) * (
            len(text) * BYTES_PER_CHARACTER // 2
        )
        return SynthesizedSpeech(audio=audio, sample_rate=SYNTHESIS_SAMPLE_RATE)

    async def aclose(self) -> None:
        return None
