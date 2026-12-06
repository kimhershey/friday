"""
@file test_speech_engines.py
@description 음성 인식 서버와 음성 합성 서버를 부르는 HTTP 어댑터(IF-07)를 가짜 서버로 확인합니다.
@module backend.tests.test_speech_engines
"""

import json
from collections.abc import AsyncIterator

import httpx
import pytest

from backend.app.adapters.http_speech_engines import HttpSpeechRecognizer, HttpSpeechSynthesizer
from backend.app.ports.speech_engines import SpeechEngineError
from shared.config.settings import SpeechLinkSettings
from shared.protocol.speech_link import (
    AUDIO_CONTENT_TYPE,
    SAMPLE_RATE_HEADER,
    STT_TRANSCRIBE_PATH,
    TTS_SYNTHESIZE_PATH,
)

_SETTINGS = SpeechLinkSettings(_env_file=None)


async def _chunks(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


async def test_recognizer_streams_the_audio_and_reads_the_text() -> None:
    seen: list[httpx.Request] = []

    async def serve(request: httpx.Request) -> httpx.Response:
        await request.aread()
        seen.append(request)
        return httpx.Response(200, json={"text": "안녕하세요", "confidence": 0.8})

    recognizer = HttpSpeechRecognizer(_SETTINGS, transport=httpx.MockTransport(serve))
    transcript = await recognizer.transcribe(_chunks(b"\x01\x00", b"\x02\x00"), sample_rate=16000)
    await recognizer.aclose()

    assert (transcript.text, transcript.confidence) == ("안녕하세요", 0.8)
    request = seen[0]
    assert request.url.path == STT_TRANSCRIBE_PATH
    assert request.url.params["sample_rate"] == "16000"
    assert request.url.port == _SETTINGS.stt_port
    assert request.headers["content-type"] == AUDIO_CONTENT_TYPE
    assert request.content == b"\x01\x00\x02\x00"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503),
        httpx.Response(200, json={"words": []}),
        httpx.Response(200, content=b"not json"),
    ],
)
async def test_recognizer_reports_a_server_that_cannot_answer(response: httpx.Response) -> None:
    recognizer = HttpSpeechRecognizer(
        _SETTINGS, transport=httpx.MockTransport(lambda _request: response)
    )

    with pytest.raises(SpeechEngineError):
        await recognizer.transcribe(_chunks(b"\x01\x00"), sample_rate=16000)


async def test_recognizer_reports_a_server_that_is_down() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    recognizer = HttpSpeechRecognizer(_SETTINGS, transport=httpx.MockTransport(refuse))

    with pytest.raises(SpeechEngineError):
        await recognizer.transcribe(_chunks(b"\x01\x00"), sample_rate=16000)


async def test_synthesizer_sends_the_sentence_and_reads_the_audio() -> None:
    seen: list[httpx.Request] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"\x01\x00" * 4, headers={SAMPLE_RATE_HEADER: "24000"})

    synthesizer = HttpSpeechSynthesizer(_SETTINGS, transport=httpx.MockTransport(serve))
    speech = await synthesizer.synthesize("안녕하세요.")
    await synthesizer.aclose()

    assert (speech.audio, speech.sample_rate) == (b"\x01\x00" * 4, 24000)
    assert seen[0].url.path == TTS_SYNTHESIZE_PATH
    assert seen[0].url.port == _SETTINGS.tts_port
    assert json.loads(seen[0].read()) == {"text": "안녕하세요.", "speed": 1.0}


@pytest.mark.parametrize(("asked", "sent"), [(0.85, 0.85), (1.5, 1.5), (0.1, 0.5), (9.0, 2.0)])
async def test_synthesizer_sends_the_speed_within_the_range_the_server_takes(
    asked: float, sent: float
) -> None:
    seen: list[httpx.Request] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"\x01\x00" * 4, headers={SAMPLE_RATE_HEADER: "24000"})

    synthesizer = HttpSpeechSynthesizer(_SETTINGS, transport=httpx.MockTransport(serve))
    await synthesizer.synthesize("안녕하세요.", speed=asked)
    await synthesizer.aclose()

    assert json.loads(seen[0].read())["speed"] == sent


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        # 표본 주파수를 알려 주지 않음
        httpx.Response(200, content=b"\x01\x00"),
        # 표본 주파수가 범위를 벗어남
        httpx.Response(200, content=b"\x01\x00", headers={SAMPLE_RATE_HEADER: "1000"}),
        httpx.Response(200, content=b"\x01\x00", headers={SAMPLE_RATE_HEADER: "fast"}),
        # 소리가 없거나 16비트 단위가 아님
        httpx.Response(200, content=b"", headers={SAMPLE_RATE_HEADER: "24000"}),
        httpx.Response(200, content=b"\x01\x00\x02", headers={SAMPLE_RATE_HEADER: "24000"}),
    ],
)
async def test_synthesizer_refuses_audio_that_breaks_the_protocol(
    response: httpx.Response,
) -> None:
    synthesizer = HttpSpeechSynthesizer(
        _SETTINGS, transport=httpx.MockTransport(lambda _request: response)
    )

    with pytest.raises(SpeechEngineError):
        await synthesizer.synthesize("안녕하세요.")
