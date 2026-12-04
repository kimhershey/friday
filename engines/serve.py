"""
@file serve.py
@description 음성 엔진 서버 — 앱을 띄우고, 모델을 올리지 못하면 서버를 내려 실패를 종료 코드로 알립니다.
@module engines.serve

모델을 올리지 못한 서버가 떠 있기만 하면, 지켜보는 쪽(작업 실행기)은 올리는 중인지 실패했는지
가리지 못하고 정해진 시간을 다 기다립니다. 그래서 실패하면 스스로 끝나고, 다시 띄우는 일은
지켜보는 쪽의 정책에 맡깁니다.
"""

import asyncio
from collections.abc import Callable

import uvicorn
from fastapi import FastAPI

from engines.runtime import Engine, EngineRunner, EngineState

# 모델을 올리지 못해 끝날 때의 종료 코드.
LOAD_FAILED_EXIT_CODE = 3
# 끝낼 때 하던 요청을 기다리는 시간(초).
_GRACEFUL_SHUTDOWN_SECONDS = 3


async def watch_load[EngineT: Engine](
    runner: EngineRunner[EngineT], on_failed: Callable[[], None]
) -> None:
    """
    모델을 올리는 일이 끝날 때까지 지켜보다가, 올리지 못했으면 알립니다.

    @param runner: 지켜볼 엔진 실행기
    @param on_failed: 올리지 못했을 때 부를 함수
    """
    state = await runner.wait_settled()
    if state is EngineState.FAILED:
        on_failed()


async def _serve(app: FastAPI, host: str, port: int) -> int:
    """서버를 띄우고 끝날 때까지 기다립니다. 종료 코드를 돌려줍니다."""
    runner: EngineRunner[Engine] = app.state.runner
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=_GRACEFUL_SHUTDOWN_SECONDS,
    )
    server = uvicorn.Server(config)

    def _stop() -> None:
        server.should_exit = True

    # 모델을 올리지 못하면 서버를 내립니다.
    watcher = asyncio.create_task(watch_load(runner, _stop))
    try:
        await server.serve()
    finally:
        watcher.cancel()

    if runner.state is EngineState.FAILED:
        return LOAD_FAILED_EXIT_CODE
    return 0


def serve_engine(app: FastAPI, *, host: str, port: int) -> int:
    """
    음성 엔진 서버를 띄웁니다. 끝내라는 신호를 받거나 모델을 올리지 못할 때까지 돌아오지 않습니다.

    @param app: `app.state.runner`에 엔진 실행기가 있는 앱
    @param host: 접속을 받을 주소
    @param port: 접속을 받을 포트
    @returns: 종료 코드. 모델을 올리지 못했으면 `LOAD_FAILED_EXIT_CODE`, 아니면 0
    """
    return asyncio.run(_serve(app, host, port))
