"""
@file runtime.py
@description 음성 엔진 서버 — 엔진 하나를 올리고, 요청을 한 번에 하나씩 엔진에 넘기는 공통 도구입니다.
@module engines.runtime

모델을 올리는 일과 추론은 오래 걸리고 이벤트 루프를 붙잡으므로 따로 도는 스레드에서 합니다.
엔진은 한 번에 한 요청만 다룹니다. 음성 대화는 말 하나, 문장 하나씩 차례로 오기 때문입니다.
"""

import asyncio
import logging
from collections.abc import Callable
from enum import StrEnum
from typing import Protocol

logger = logging.getLogger(__name__)


class EngineState(StrEnum):
    """엔진의 상태. `/health`가 이 값을 알려 줍니다."""

    LOADING = "loading"
    READY = "ready"
    FAILED = "failed"


class EngineLoadError(Exception):
    """모델을 올리지 못했을 때의 오류. 엔진 구현이 냅니다."""


class EngineRunError(Exception):
    """요청 하나를 처리하지 못했을 때의 오류. 엔진 구현이 냅니다."""


class EngineNotReadyError(Exception):
    """엔진이 아직 준비되지 않았거나 올리지 못한 상태에서 요청이 왔을 때의 오류."""

    def __init__(self, state: EngineState) -> None:
        super().__init__(f"엔진이 준비되지 않았습니다: {state.value}")
        self.state = state


class Engine(Protocol):
    """서버가 올리고 내리는 엔진의 공통 모양."""

    def load(self) -> None:
        """
        모델을 올립니다. 끝날 때까지 돌아오지 않습니다.

        @raises EngineLoadError: 올리지 못했을 때
        """
        ...

    def close(self) -> None:
        """모델을 내리고 쓰던 자원을 돌려줍니다."""
        ...


class EngineRunner[EngineT: Engine]:
    """엔진 하나를 올리고, 요청을 차례대로 넘기는 실행기."""

    def __init__(self, engine: EngineT) -> None:
        """
        @param engine: 올릴 엔진
        """
        self._engine = engine
        self._state = EngineState.LOADING
        self._lock = asyncio.Lock()
        self._load_task: asyncio.Task[None] | None = None
        # 모델을 올리는 일이 끝나면(준비됐든 실패했든) 켜집니다.
        self._settled = asyncio.Event()

    @property
    def state(self) -> EngineState:
        """엔진의 지금 상태."""
        return self._state

    def start(self) -> None:
        """모델을 올리기 시작합니다. 올리는 동안에도 서버는 상태를 답합니다."""
        self._load_task = asyncio.create_task(self._load())

    async def wait_loaded(self) -> EngineState:
        """
        모델을 올리는 일이 끝나기를 기다립니다.

        @returns: 끝난 뒤의 상태(준비됨 또는 실패)
        """
        if self._load_task is not None:
            await asyncio.wait([self._load_task])
        return self._state

    async def wait_settled(self) -> EngineState:
        """
        모델을 올리는 일이 끝나기를 기다립니다. 아직 올리기 시작하지 않았어도 기다립니다.

        @returns: 끝난 뒤의 상태(준비됨 또는 실패)
        """
        await self._settled.wait()
        return self._state

    async def run[ResultT](self, call: Callable[[EngineT], ResultT]) -> ResultT:
        """
        엔진에 요청 하나를 넘깁니다. 앞선 요청이 끝난 뒤에 돕니다.

        @param call: 엔진을 받아 결과를 내는 함수. 따로 도는 스레드에서 불립니다.
        @returns: 함수의 결과
        @raises EngineNotReadyError: 엔진이 준비되지 않았을 때
        @raises EngineRunError: 엔진이 요청을 처리하지 못했을 때
        """
        if self._state is not EngineState.READY:
            raise EngineNotReadyError(self._state)
        async with self._lock:
            return await asyncio.to_thread(call, self._engine)

    async def aclose(self) -> None:
        """하던 요청이 끝나기를 기다린 뒤 엔진을 내립니다."""
        await self.wait_loaded()
        async with self._lock:
            await asyncio.to_thread(self._engine.close)

    async def _load(self) -> None:
        try:
            await asyncio.to_thread(self._engine.load)
        except EngineLoadError as error:
            self._state = EngineState.FAILED
            logger.error("모델을 올리지 못했습니다: %s", error)
        else:
            self._state = EngineState.READY
            logger.info("모델을 올렸습니다")
        finally:
            self._settled.set()
