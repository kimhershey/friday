"""
@file app.py
@description 음성 인식 서버 — 엔진, 서비스, 경로를 묶어 앱을 만듭니다.
@module engines.stt.app
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from engines.errors import install_error_handlers
from engines.health import create_health_router
from engines.runtime import EngineRunner
from engines.stt.ports import TranscriptionEngine
from engines.stt.router import create_transcribe_router
from engines.stt.service import TranscriptionService


def create_app(engine: TranscriptionEngine, *, max_audio_seconds: float) -> FastAPI:
    """
    음성 인식 서버의 앱을 만듭니다. 서버가 뜨면 모델을 올리기 시작합니다.

    @param engine: 음성 인식 엔진
    @param max_audio_seconds: 말 하나로 받는 소리의 최대 길이(초)
    @returns: FastAPI 앱. `app.state.runner`로 엔진 실행기를 볼 수 있습니다.
    """
    runner: EngineRunner[TranscriptionEngine] = EngineRunner(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        runner.start()
        try:
            yield
        finally:
            await runner.aclose()

    app = FastAPI(title="FRIDAY STT", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.runner = runner
    service = TranscriptionService(runner, max_audio_seconds=max_audio_seconds)
    app.include_router(create_health_router(runner))
    app.include_router(create_transcribe_router(service))
    install_error_handlers(app)
    return app
