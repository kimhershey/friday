"""
@file router.py
@description 음성 인식 서버 — IF-07의 음성 인식 경로(`POST /v1/transcribe`)입니다.
@module engines.stt.router
"""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from engines.stt.service import TranscriptionService
from shared.domain.voice import SAMPLE_RATE_MAX, SAMPLE_RATE_MIN
from shared.protocol.speech_link import (
    SAMPLE_RATE_PARAMETER,
    STT_TRANSCRIBE_PATH,
    TranscribeResponse,
)


def create_transcribe_router(service: TranscriptionService) -> APIRouter:
    """
    음성 인식 경로를 만듭니다.

    @param service: 음성 인식의 업무 로직
    @returns: `/v1/transcribe` 하나가 있는 라우터
    """
    router = APIRouter()

    @router.post(STT_TRANSCRIBE_PATH)
    async def transcribe(
        request: Request,
        sample_rate: Annotated[
            int, Query(alias=SAMPLE_RATE_PARAMETER, ge=SAMPLE_RATE_MIN, le=SAMPLE_RATE_MAX)
        ],
    ) -> TranscribeResponse:
        # 본문은 말하는 도중에 이어서 들어옵니다. 다 받은 뒤에 글로 바꿉니다.
        result = await service.transcribe(request.stream(), sample_rate)
        return TranscribeResponse(text=result.text, confidence=result.confidence)

    return router
