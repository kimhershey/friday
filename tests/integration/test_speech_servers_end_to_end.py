"""
@file test_speech_servers_end_to_end.py
@description 백엔드의 음성 어댑터와 음성 인식·합성 서버를 실제 코드끼리 이어, 양쪽이 IF-07을 같은 뜻으로 쓰는지 확인합니다.
@module tests.integration.test_speech_servers_end_to_end

백엔드의 HTTP 어댑터가 서버의 앱을 직접 부릅니다(소켓 없이). 모델을 돌리는 엔진만 가짜입니다.
"""

from collections.abc import AsyncIterator

import httpx
import pytest

from backend.app.adapters.http_speech_engines import HttpSpeechRecognizer, HttpSpeechSynthesizer
from backend.app.ports.speech_engines import SpeechEngineError
from engines.stt.app import create_app as create_stt_app
from engines.stt.ports import Transcription
from engines.tests.speech_fakes import (
    BYTES_PER_CHARACTER,
    SAMPLE_RATE,
    FakeSynthesisEngine,
    FakeTranscriptionEngine,
)
from engines.tts.app import create_app as create_tts_app
from shared.config.settings import SpeechLinkSettings

_SETTINGS = SpeechLinkSettings(_env_file=None)
_CHUNK = b"\x01\x02" * 1600


async def _microphone(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


async def test_backend_adapter_gets_text_from_the_stt_server() -> None:
    engine = FakeTranscriptionEngine()
    engine.result = Transcription(text=" 지금 몇 시야? ", confidence=0.9)
    app = create_stt_app(engine, max_audio_seconds=60.0)

    async with app.router.lifespan_context(app):
        await app.state.runner.wait_loaded()
        recognizer = HttpSpeechRecognizer(_SETTINGS, transport=httpx.ASGITransport(app=app))
        transcript = await recognizer.transcribe(
            _microphone(_CHUNK, _CHUNK), sample_rate=SAMPLE_RATE
        )
        await recognizer.aclose()

    assert (transcript.text, transcript.confidence) == ("지금 몇 시야?", 0.9)
    assert engine.heard == [(_CHUNK * 2, SAMPLE_RATE)]


async def test_backend_adapter_gets_audio_from_the_tts_server() -> None:
    engine = FakeSynthesisEngine()
    app = create_tts_app(engine)
    sentence = "회의는 네 시에 있어요."

    async with app.router.lifespan_context(app):
        await app.state.runner.wait_loaded()
        synthesizer = HttpSpeechSynthesizer(_SETTINGS, transport=httpx.ASGITransport(app=app))
        speech = await synthesizer.synthesize(sentence)
        await synthesizer.aclose()

    assert speech.sample_rate == SAMPLE_RATE
    assert len(speech.audio) == len(sentence) * BYTES_PER_CHARACTER
    assert engine.texts == [sentence]


async def test_backend_adapter_sees_a_server_that_is_not_ready_as_an_engine_error() -> None:
    engine = FakeSynthesisEngine()
    engine.fails_to_load = True
    app = create_tts_app(engine)

    async with app.router.lifespan_context(app):
        await app.state.runner.wait_loaded()
        synthesizer = HttpSpeechSynthesizer(_SETTINGS, transport=httpx.ASGITransport(app=app))
        with pytest.raises(SpeechEngineError):
            await synthesizer.synthesize("안녕하세요.")
        await synthesizer.aclose()
