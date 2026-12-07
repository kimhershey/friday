"""
@file http_speech_engines.py
@description 어댑터(SVC-VOICE-04, 05) — 음성 인식 서버(EU-06)와 음성 합성 서버(EU-07)를 HTTP로 부릅니다(IF-07).
@module backend.app.adapters.http_speech_engines

서버를 띄우고 감시하는 일은 작업 실행기가 합니다. 여기서는 접속만 합니다.
"""

from collections.abc import AsyncIterator

import httpx
from pydantic import ValidationError

from backend.app.ports.speech_engines import SpeechEngineError, SynthesizedSpeech, Transcript
from shared.config.settings import SpeechLinkSettings
from shared.domain.voice import PCM_SAMPLE_BYTES, SAMPLE_RATE_MAX, SAMPLE_RATE_MIN
from shared.protocol.speech_link import (
    AUDIO_CONTENT_TYPE,
    SAMPLE_RATE_HEADER,
    SAMPLE_RATE_PARAMETER,
    SPEECH_SPEED_MAX,
    SPEECH_SPEED_MIN,
    STT_TRANSCRIBE_PATH,
    SYNTHESIS_TEXT_LIMIT,
    TTS_SYNTHESIZE_PATH,
    SynthesizeRequest,
    TranscribeResponse,
)


def _create_client(
    base_url: str, settings: SpeechLinkSettings, transport: httpx.AsyncBaseTransport | None
) -> httpx.AsyncClient:
    """서버로 가는 HTTP 클라이언트를 만듭니다. 이 PC 안의 연결이라 프록시 설정은 읽지 않습니다."""
    timeout = httpx.Timeout(
        connect=settings.connect_timeout_seconds,
        read=settings.read_timeout_seconds,
        write=settings.read_timeout_seconds,
        pool=settings.connect_timeout_seconds,
    )
    return httpx.AsyncClient(
        base_url=base_url, timeout=timeout, transport=transport, trust_env=False
    )


class HttpSpeechRecognizer:
    """
    음성 인식 서버를 부르는 어댑터.

    @param settings: IF-07의 주소와 제한 시간(환경변수에서 읽은 값)
    @param transport: HTTP 전송 계층. 테스트에서만 넣습니다.
    """

    def __init__(
        self, settings: SpeechLinkSettings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._client = _create_client(settings.stt_base_url, settings, transport)

    async def transcribe(self, audio: AsyncIterator[bytes], *, sample_rate: int) -> Transcript:
        """말 하나의 소리를 받는 대로 서버에 이어서 보내고, 알아들은 글을 받습니다."""
        try:
            response = await self._client.post(
                STT_TRANSCRIBE_PATH,
                params={SAMPLE_RATE_PARAMETER: sample_rate},
                headers={"Content-Type": AUDIO_CONTENT_TYPE},
                content=audio,
            )
            response.raise_for_status()
            result = TranscribeResponse.model_validate_json(response.content)
        except httpx.HTTPError as error:
            raise SpeechEngineError("음성 인식 서버가 답하지 않습니다") from error
        except ValidationError as error:
            raise SpeechEngineError("음성 인식 서버의 답이 규약과 다릅니다") from error
        return Transcript(text=result.text, confidence=result.confidence)

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        await self._client.aclose()


class HttpSpeechSynthesizer:
    """
    음성 합성 서버를 부르는 어댑터.

    @param settings: IF-07의 주소와 제한 시간(환경변수에서 읽은 값)
    @param transport: HTTP 전송 계층. 테스트에서만 넣습니다.
    """

    def __init__(
        self, settings: SpeechLinkSettings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._client = _create_client(settings.tts_base_url, settings, transport)

    async def synthesize(self, text: str, *, speed: float = 1.0) -> SynthesizedSpeech:
        """문장 하나를 서버에 보내 음성을 받습니다. 속도는 서버가 받는 범위 안으로 맞춥니다."""
        bounded_speed = max(SPEECH_SPEED_MIN, min(SPEECH_SPEED_MAX, speed))
        request = SynthesizeRequest(text=text[:SYNTHESIS_TEXT_LIMIT], speed=bounded_speed)
        try:
            response = await self._client.post(
                TTS_SYNTHESIZE_PATH, json=request.model_dump(mode="json")
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise SpeechEngineError("음성 합성 서버가 답하지 않습니다") from error

        # 표본 주파수와 소리의 모양을 확인합니다. 틀린 소리를 재생하면 잡음이 납니다.
        sample_rate = _read_sample_rate(response.headers.get(SAMPLE_RATE_HEADER))
        audio = response.content
        if not audio or len(audio) % PCM_SAMPLE_BYTES != 0:
            raise SpeechEngineError("음성 합성 서버가 준 소리의 모양이 규약과 다릅니다")
        return SynthesizedSpeech(audio=audio, sample_rate=sample_rate)

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        await self._client.aclose()


def _read_sample_rate(raw: str | None) -> int:
    """응답 머리말의 표본 주파수를 읽습니다."""
    if raw is None or not raw.isdecimal():
        raise SpeechEngineError("음성 합성 서버가 표본 주파수를 알려 주지 않았습니다")
    sample_rate = int(raw)
    if not SAMPLE_RATE_MIN <= sample_rate <= SAMPLE_RATE_MAX:
        raise SpeechEngineError("음성 합성 서버가 알린 표본 주파수가 범위를 벗어났습니다")
    return sample_rate
