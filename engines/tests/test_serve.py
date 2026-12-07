"""
@file test_serve.py
@description 음성 엔진 서버가 모델을 올리지 못하면 스스로 끝나 실패를 종료 코드로 알리는지 확인합니다.
@module engines.tests.test_serve
"""

import asyncio

from engines.runtime import EngineRunner
from engines.serve import LOAD_FAILED_EXIT_CODE, serve_engine, watch_load
from engines.stt.app import create_app
from engines.stt.ports import TranscriptionEngine
from engines.tests.speech_fakes import FakeTranscriptionEngine


async def test_a_failed_load_is_reported_once_it_is_known() -> None:
    engine = FakeTranscriptionEngine()
    engine.fails_to_load = True
    engine.load_gate.clear()
    runner: EngineRunner[TranscriptionEngine] = EngineRunner(engine)
    calls: list[str] = []
    runner.start()

    watcher = asyncio.create_task(watch_load(runner, lambda: calls.append("failed")))
    await asyncio.sleep(0.02)
    # 올리는 중에는 알리지 않습니다.
    assert calls == []
    engine.load_gate.set()
    await asyncio.wait_for(watcher, timeout=2)

    assert calls == ["failed"]
    await runner.aclose()


async def test_a_loaded_engine_is_not_reported() -> None:
    runner: EngineRunner[TranscriptionEngine] = EngineRunner(FakeTranscriptionEngine())
    calls: list[str] = []
    runner.start()

    await asyncio.wait_for(watch_load(runner, lambda: calls.append("failed")), timeout=2)

    assert calls == []
    await runner.aclose()


def test_the_server_ends_with_a_failure_code_when_the_model_cannot_be_loaded() -> None:
    engine = FakeTranscriptionEngine()
    engine.fails_to_load = True
    app = create_app(engine, max_audio_seconds=10)

    # 실제 서버를 띄웁니다. 포트 0은 비어 있는 포트를 아무거나 받습니다.
    exit_code = serve_engine(app, host="127.0.0.1", port=0)

    assert exit_code == LOAD_FAILED_EXIT_CODE
    assert engine.is_closed
