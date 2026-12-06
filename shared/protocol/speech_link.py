"""
@file speech_link.py
@description 내부 통신 규약(CMN-PROTO) — 백엔드와 음성 인식 서버·음성 합성 서버 사이(IF-07)의 요청과 응답입니다.
@module shared.protocol.speech_link

두 서버는 이 PC 안에서만 접속을 받습니다. 소리는 16비트 정수, 한 채널의 PCM 바이트로 주고받습니다.

- 음성 인식: `POST /v1/transcribe?sample_rate=16000`, 본문은 소리(application/octet-stream).
  백엔드는 말하는 도중에 본문을 이어서 보내고, 서버는 다 받으면 `TranscribeResponse`를 돌려줍니다.
- 음성 합성: `POST /v1/synthesize`, 본문은 `SynthesizeRequest`.
  서버는 소리를 본문으로 돌려주고, 표본 주파수를 `SAMPLE_RATE_HEADER`에 적습니다.
- 상태 확인: `GET /health`. 두 서버가 같은 모양(`SpeechHealthResponse`)으로 답하고, 준비됐을 때만 200입니다.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

STT_TRANSCRIBE_PATH = "/v1/transcribe"
TTS_SYNTHESIZE_PATH = "/v1/synthesize"
SPEECH_HEALTH_PATH = "/health"
SAMPLE_RATE_PARAMETER = "sample_rate"
SAMPLE_RATE_HEADER = "X-Friday-Sample-Rate"
AUDIO_CONTENT_TYPE = "application/octet-stream"

# 한 번에 음성으로 만드는 글의 최대 길이(글자).
SYNTHESIS_TEXT_LIMIT = 2_000
# 말하는 빠르기의 배수가 가질 수 있는 범위. 1이 음성 합성 서버에 설정한 보통 빠르기입니다.
SPEECH_SPEED_MIN = 0.5
SPEECH_SPEED_MAX = 2.0


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SpeechEngineState(StrEnum):
    """음성 서버가 올리는 엔진의 상태. `/health`가 이 값을 알려 줍니다."""

    LOADING = "loading"
    READY = "ready"
    FAILED = "failed"


class SpeechHealthResponse(_Message):
    """
    음성 서버의 상태.

    @param state: 엔진의 상태(올리는 중, 준비됨, 실패)
    """

    state: SpeechEngineState


class TranscribeResponse(_Message):
    """
    음성 인식의 결과.

    @param text: 알아들은 글. 말이 없었으면 빈 글
    @param confidence: 인식 신뢰도(0~1). 엔진이 알려 주지 않으면 None
    """

    text: str
    confidence: Annotated[float, Field(ge=0.0, le=1.0)] | None = None


class SynthesizeRequest(_Message):
    """
    음성 합성의 요청.

    @param text: 소리 낼 문장
    @param speed: 말하는 빠르기의 배수(1이 보통). 사용자가 고른 빠르기입니다(VR-14).
    """

    text: Annotated[str, Field(min_length=1, max_length=SYNTHESIS_TEXT_LIMIT)]
    speed: Annotated[float, Field(ge=SPEECH_SPEED_MIN, le=SPEECH_SPEED_MAX)] = 1.0
