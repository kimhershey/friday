"""
@file router.py
@description 음성 합성 서버 — IF-07의 음성 합성 경로(`POST /v1/synthesize`)입니다.
@module engines.tts.router
"""

from fastapi import APIRouter, Response

from engines.tts.service import SynthesisService
from shared.protocol.speech_link import (
    AUDIO_CONTENT_TYPE,
    SAMPLE_RATE_HEADER,
    TTS_SYNTHESIZE_PATH,
    SynthesizeRequest,
)


def create_synthesize_router(service: SynthesisService) -> APIRouter:
    """
    음성 합성 경로를 만듭니다.

    @param service: 음성 합성의 업무 로직
    @returns: `/v1/synthesize` 하나가 있는 라우터
    """
    router = APIRouter()

    @router.post(TTS_SYNTHESIZE_PATH)
    async def synthesize(body: SynthesizeRequest) -> Response:
        result = await service.synthesize(body.text, body.speed)
        return Response(
            content=result.audio,
            media_type=AUDIO_CONTENT_TYPE,
            headers={SAMPLE_RATE_HEADER: str(result.sample_rate)},
        )

    return router
