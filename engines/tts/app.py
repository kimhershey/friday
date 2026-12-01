"""
@file app.py
@description 음성 합성 서버 — 엔진, 서비스, 경로를 묶어 앱을 만듭니다.
@module engines.tts.app
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from engines.errors import install_error_handlers
from engines.health import create_health_router
from engines.runtime import EngineRunner
from engines.tts.ports import SynthesisEngine
from engines.tts.router import create_synthesize_router
from engines.tts.service import SynthesisService


def create_app(engine: SynthesisEngine) -> FastAPI:
    """
    음성 합성 서버의 앱을 만듭니다. 서버가 뜨면 모델을 올리기 시작합니다.

    @param engine: 음성 합성 엔진
    @returns: FastAPI 앱. `app.state.runner`로 엔진 실행기를 볼 수 있습니다.
    """
    runner: EngineRunner[SynthesisEngine] = EngineRunner(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        runner.start()
        try:
            yield
        finally:
            await runner.aclose()

    app = FastAPI(title="FRIDAY TTS", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.runner = runner
    app.include_router(create_health_router(runner))
    app.include_router(create_synthesize_router(SynthesisService(runner)))
    install_error_handlers(app)
    return app
