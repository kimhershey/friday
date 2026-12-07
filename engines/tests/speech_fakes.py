"""
@file speech_fakes.py
@description 음성 엔진 서버 테스트가 쓰는 가짜 엔진과, 앱을 띄워 요청을 보내는 도구입니다.
@module engines.tests.speech_fakes
"""

import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from engines.runtime import EngineLoadError, EngineRunError
from engines.stt.ports import Transcription
from engines.tts.ports import Synthesis

SAMPLE_RATE = 16_000
# 가짜 합성 엔진이 글자 하나마다 만드는 소리의 크기(바이트).
BYTES_PER_CHARACTER = 320


class _FakeEngine:
    """올리기와 내리기를 흉내 내는 가짜 엔진의 공통 부분."""

    def __init__(self) -> None:
        # 꺼 두면 모델을 올리는 일이 끝나지 않습니다(올리는 중인 상황).
        self.load_gate = threading.Event()
        self.load_gate.set()
        self.fails_to_load = False
        self.fails_to_run = False
        self.is_closed = False
        # 한 요청을 처리하는 데 걸리는 시간(초)과, 동시에 처리한 요청의 최대 수.
        self.work_seconds = 0.0
        self.max_concurrency = 0
        self._running = 0
        self._count_lock = threading.Lock()

    def load(self) -> None:
        self.load_gate.wait(timeout=5.0)
        if self.fails_to_load:
            raise EngineLoadError("시험용 실패: 모델 파일 없음")

    def close(self) -> None:
        self.is_closed = True

    def _work(self) -> None:
        """요청 하나를 처리하는 시간을 흉내 내고, 겹쳐 돌았는지 셉니다."""
        with self._count_lock:
            self._running += 1
            self.max_concurrency = max(self.max_concurrency, self._running)
        try:
            time.sleep(self.work_seconds)
            if self.fails_to_run:
                raise EngineRunError("시험용 실패: 비밀스러운 내부 사정")
        finally:
            with self._count_lock:
                self._running -= 1


class FakeTranscriptionEngine(_FakeEngine):
    """정해 둔 글을 돌려주는 가짜 음성 인식 엔진."""

    def __init__(self) -> None:
        super().__init__()
        self.result = Transcription(text="안녕하세요", confidence=0.9)
        self.heard: list[tuple[bytes, int]] = []

    def transcribe(self, audio: bytes, sample_rate: int) -> Transcription:
        self.heard.append((audio, sample_rate))
        self._work()
        return self.result


class FakeSynthesisEngine(_FakeEngine):
    """글자 수에 비례하는 길이의 소리를 만드는 가짜 음성 합성 엔진."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []
        # 받은 말하는 빠르기(문장마다).
        self.speeds: list[float] = []
        # 넣어 두면 이 결과를 그대로 돌려줍니다(규약과 다른 소리를 흉내 낼 때).
        self.forced_result: Synthesis | None = None

    def synthesize(self, text: str, speed: float) -> Synthesis:
        self.texts.append(text)
        self.speeds.append(speed)
        self._work()
        if self.forced_result is not None:
            return self.forced_result
        return Synthesis(audio=bytes(len(text) * BYTES_PER_CHARACTER), sample_rate=SAMPLE_RATE)


@asynccontextmanager
async def serving(app: FastAPI, *, wait_loaded: bool = True) -> AsyncIterator[httpx.AsyncClient]:
    """
    앱을 띄우고(시작과 끝의 처리를 포함) 요청을 보낼 클라이언트를 내줍니다.

    @param app: 음성 엔진 서버의 앱
    @param wait_loaded: 모델을 올리는 일이 끝날 때까지 기다릴지
    """
    async with app.router.lifespan_context(app):
        if wait_loaded:
            await app.state.runner.wait_loaded()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://engine.test") as client:
            yield client
