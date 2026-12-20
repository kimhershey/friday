"""
@file test_stt_server.py
@description 음성 인식 서버가 IF-07대로 소리를 받아 글을 돌려주고, 상태와 오류를 정해 둔 모양으로 답하는지 확인합니다.
@module engines.tests.test_stt_server
"""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from starlette.types import Message, Scope

from engines.errors import (
    CODE_ENGINE_FAILED,
    CODE_ENGINE_NOT_READY,
    CODE_REQUEST_TOO_LARGE,
    STATUS_CLIENT_CLOSED_REQUEST,
)
from engines.health import HEALTH_PATH
from engines.stt.app import create_app
from engines.stt.ports import Transcription
from engines.tests.speech_fakes import SAMPLE_RATE, FakeTranscriptionEngine, serving
from shared.protocol.speech_link import STT_TRANSCRIBE_PATH

_MAX_AUDIO_SECONDS = 1.0
# 0.1초 분량의 소리.
_CHUNK = b"\x01\x02" * 1600
_PARAMS = {"sample_rate": SAMPLE_RATE}


@pytest.fixture
def engine() -> FakeTranscriptionEngine:
    return FakeTranscriptionEngine()


@pytest.fixture
async def client(engine: FakeTranscriptionEngine) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(engine, max_audio_seconds=_MAX_AUDIO_SECONDS)
    async with serving(app) as http_client:
        yield http_client


async def _chunks(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


async def test_audio_sent_in_pieces_comes_back_as_text(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    engine.result = Transcription(text="  지금 몇 시야?  ", confidence=0.87)

    response = await client.post(
        STT_TRANSCRIBE_PATH, params=_PARAMS, content=_chunks(_CHUNK, _CHUNK, _CHUNK)
    )

    assert response.status_code == 200
    assert response.json() == {"text": "지금 몇 시야?", "confidence": 0.87}
    assert engine.heard == [(_CHUNK * 3, SAMPLE_RATE)]


async def test_confidence_is_optional_and_kept_in_range(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    engine.result = Transcription(text="네")
    without = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK)
    engine.result = Transcription(text="네", confidence=1.3)
    too_high = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK)

    assert without.json() == {"text": "네", "confidence": None}
    assert too_high.json() == {"text": "네", "confidence": 1.0}


async def test_no_audio_is_empty_text_without_running_the_engine(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    empty = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=b"")
    one_byte = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=b"\x01")

    assert empty.json() == {"text": "", "confidence": None}
    assert one_byte.json() == {"text": "", "confidence": None}
    assert engine.heard == []


async def test_odd_trailing_byte_is_dropped(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK + b"\x07")

    assert engine.heard == [(_CHUNK, SAMPLE_RATE)]


async def test_audio_longer_than_the_limit_is_refused(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    at_limit = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK * 10)
    over_limit = await client.post(
        STT_TRANSCRIBE_PATH, params=_PARAMS, content=_chunks(*[_CHUNK] * 11)
    )

    assert at_limit.status_code == 200
    assert over_limit.status_code == 413
    assert over_limit.json() == {"code": CODE_REQUEST_TOO_LARGE}
    assert len(engine.heard) == 1


@pytest.mark.parametrize("params", [{}, {"sample_rate": 4_000}, {"sample_rate": "fast"}])
async def test_sample_rate_must_be_given_and_in_range(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine, params: dict[str, int | str]
) -> None:
    response = await client.post(STT_TRANSCRIBE_PATH, params=params, content=_CHUNK)

    assert response.status_code == 422
    assert engine.heard == []


async def test_engine_failure_is_reported_without_its_message(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    engine.fails_to_run = True

    response = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK)

    assert response.status_code == 500
    assert response.json() == {"code": CODE_ENGINE_FAILED}
    assert "비밀" not in response.text


async def test_requests_reach_the_engine_one_at_a_time(
    client: httpx.AsyncClient, engine: FakeTranscriptionEngine
) -> None:
    engine.work_seconds = 0.05

    responses = await asyncio.gather(
        *[client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK) for _ in range(3)]
    )

    assert [response.status_code for response in responses] == [200, 200, 200]
    assert engine.max_concurrency == 1


async def test_health_follows_the_model_load() -> None:
    engine = FakeTranscriptionEngine()
    engine.load_gate.clear()
    app = create_app(engine, max_audio_seconds=_MAX_AUDIO_SECONDS)

    async with serving(app, wait_loaded=False) as client:
        # 모델을 올리는 동안에는 준비되지 않았다고 답하고, 요청도 받지 않습니다.
        loading = await client.get(HEALTH_PATH)
        refused = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK)
        engine.load_gate.set()
        await app.state.runner.wait_loaded()
        ready = await client.get(HEALTH_PATH)

    assert (loading.status_code, loading.json()) == (503, {"state": "loading"})
    assert (refused.status_code, refused.json()) == (503, {"code": CODE_ENGINE_NOT_READY})
    assert (ready.status_code, ready.json()) == (200, {"state": "ready"})
    # 서버가 내려갈 때 모델을 내립니다.
    assert engine.is_closed


async def test_health_reports_a_failed_load() -> None:
    engine = FakeTranscriptionEngine()
    engine.fails_to_load = True
    app = create_app(engine, max_audio_seconds=_MAX_AUDIO_SECONDS)

    async with serving(app) as client:
        health = await client.get(HEALTH_PATH)
        refused = await client.post(STT_TRANSCRIBE_PATH, params=_PARAMS, content=_CHUNK)

    assert (health.status_code, health.json()) == (503, {"state": "failed"})
    assert refused.status_code == 503


async def test_a_request_dropped_while_listening_ends_quietly() -> None:
    engine = FakeTranscriptionEngine()
    app = create_app(engine, max_audio_seconds=_MAX_AUDIO_SECONDS)
    sent: list[Message] = []

    async def receive() -> Message:
        # 듣기를 그만둔 호스트 에이전트가 소리를 보내다 말고 요청을 끊습니다.
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": STT_TRANSCRIBE_PATH,
        "raw_path": STT_TRANSCRIBE_PATH.encode(),
        "query_string": f"sample_rate={SAMPLE_RATE}".encode(),
        "headers": [],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8111),
    }

    async with serving(app):
        # 오류로 새지 않고(로그에 역추적이 쌓이지 않고) 정해 둔 상태 코드로 끝납니다.
        await app(scope, receive, send)

    assert sent[0]["status"] == STATUS_CLIENT_CLOSED_REQUEST
    assert engine.heard == []
