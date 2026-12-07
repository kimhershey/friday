"""
@file test_tts_server.py
@description 음성 합성 서버가 IF-07대로 문장을 받아 소리를 돌려주고, 규약과 다른 소리는 내보내지 않는지 확인합니다.
@module engines.tests.test_tts_server
"""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest

from engines.errors import CODE_ENGINE_FAILED, CODE_ENGINE_NOT_READY
from engines.health import HEALTH_PATH
from engines.tests.speech_fakes import (
    BYTES_PER_CHARACTER,
    SAMPLE_RATE,
    FakeSynthesisEngine,
    serving,
)
from engines.tts.app import create_app
from engines.tts.ports import Synthesis
from shared.protocol.speech_link import (
    AUDIO_CONTENT_TYPE,
    SAMPLE_RATE_HEADER,
    SYNTHESIS_TEXT_LIMIT,
    TTS_SYNTHESIZE_PATH,
)

_SENTENCE = "지금은 세 시예요."


@pytest.fixture
def engine() -> FakeSynthesisEngine:
    return FakeSynthesisEngine()


@pytest.fixture
async def client(engine: FakeSynthesisEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with serving(create_app(engine)) as http_client:
        yield http_client


async def test_sentence_comes_back_as_audio_with_its_sample_rate(
    client: httpx.AsyncClient, engine: FakeSynthesisEngine
) -> None:
    response = await client.post(TTS_SYNTHESIZE_PATH, json={"text": _SENTENCE})

    assert response.status_code == 200
    assert response.headers["content-type"] == AUDIO_CONTENT_TYPE
    assert response.headers[SAMPLE_RATE_HEADER] == str(SAMPLE_RATE)
    assert len(response.content) == len(_SENTENCE) * BYTES_PER_CHARACTER
    assert engine.texts == [_SENTENCE]
    # 빠르기를 적지 않으면 보통 빠르기로 말합니다.
    assert engine.speeds == [1.0]


async def test_the_speed_in_the_request_reaches_the_engine(
    client: httpx.AsyncClient, engine: FakeSynthesisEngine
) -> None:
    response = await client.post(TTS_SYNTHESIZE_PATH, json={"text": _SENTENCE, "speed": 0.8})

    assert response.status_code == 200
    assert engine.speeds == [0.8]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": ""},
        {"text": "가" * (SYNTHESIS_TEXT_LIMIT + 1)},
        {"text": "네", "x": 1},
        {"text": "네", "speed": 0.1},
        {"text": "네", "speed": 5},
    ],
)
async def test_text_must_follow_the_protocol(
    client: httpx.AsyncClient, engine: FakeSynthesisEngine, body: dict[str, object]
) -> None:
    response = await client.post(TTS_SYNTHESIZE_PATH, json=body)

    assert response.status_code == 422
    assert engine.texts == []


@pytest.mark.parametrize(
    "broken",
    [
        Synthesis(audio=b"", sample_rate=SAMPLE_RATE),
        Synthesis(audio=b"\x01\x02\x03", sample_rate=SAMPLE_RATE),
        Synthesis(audio=b"\x01\x02", sample_rate=1_000),
    ],
)
async def test_audio_that_breaks_the_protocol_is_not_sent(
    client: httpx.AsyncClient, engine: FakeSynthesisEngine, broken: Synthesis
) -> None:
    engine.forced_result = broken

    response = await client.post(TTS_SYNTHESIZE_PATH, json={"text": _SENTENCE})

    assert response.status_code == 500
    assert response.json() == {"code": CODE_ENGINE_FAILED}


async def test_engine_failure_is_reported_without_its_message(
    client: httpx.AsyncClient, engine: FakeSynthesisEngine
) -> None:
    engine.fails_to_run = True

    response = await client.post(TTS_SYNTHESIZE_PATH, json={"text": _SENTENCE})

    assert response.status_code == 500
    assert response.json() == {"code": CODE_ENGINE_FAILED}
    assert "비밀" not in response.text


async def test_sentences_reach_the_engine_one_at_a_time(
    client: httpx.AsyncClient, engine: FakeSynthesisEngine
) -> None:
    engine.work_seconds = 0.05

    responses = await asyncio.gather(
        *[client.post(TTS_SYNTHESIZE_PATH, json={"text": f"문장 {index}"}) for index in range(3)]
    )

    assert [response.status_code for response in responses] == [200, 200, 200]
    assert engine.max_concurrency == 1


async def test_requests_are_refused_until_the_model_is_loaded() -> None:
    engine = FakeSynthesisEngine()
    engine.load_gate.clear()
    app = create_app(engine)

    async with serving(app, wait_loaded=False) as client:
        loading = await client.get(HEALTH_PATH)
        refused = await client.post(TTS_SYNTHESIZE_PATH, json={"text": _SENTENCE})
        engine.load_gate.set()
        await app.state.runner.wait_loaded()
        ready = await client.get(HEALTH_PATH)
        accepted = await client.post(TTS_SYNTHESIZE_PATH, json={"text": _SENTENCE})

    assert (loading.status_code, loading.json()) == (503, {"state": "loading"})
    assert (refused.status_code, refused.json()) == (503, {"code": CODE_ENGINE_NOT_READY})
    assert (ready.status_code, ready.json()) == (200, {"state": "ready"})
    assert accepted.status_code == 200
    assert engine.is_closed
