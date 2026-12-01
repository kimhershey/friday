"""
@file service.py
@description 음성 인식 서버 — 이어서 들어오는 소리를 모아 엔진에 넘기고 결과를 다듬습니다.
@module engines.stt.service
"""

from collections.abc import AsyncIterator

from engines.errors import RequestTooLargeError
from engines.runtime import EngineRunner
from engines.stt.ports import Transcription, TranscriptionEngine
from shared.domain.voice import PCM_SAMPLE_BYTES


class TranscriptionService:
    """음성 인식의 업무 로직."""

    def __init__(
        self, runner: EngineRunner[TranscriptionEngine], *, max_audio_seconds: float
    ) -> None:
        """
        @param runner: 음성 인식 엔진의 실행기
        @param max_audio_seconds: 말 하나로 받는 소리의 최대 길이(초)
        """
        self._runner = runner
        self._max_audio_seconds = max_audio_seconds

    async def transcribe(self, chunks: AsyncIterator[bytes], sample_rate: int) -> Transcription:
        """
        말 하나의 소리를 끝까지 받아 글로 바꿉니다.

        @param chunks: 이어서 들어오는 PCM 소리
        @param sample_rate: 표본 주파수(Hz)
        @returns: 알아들은 글과 신뢰도. 소리가 없으면 빈 글
        @raises RequestTooLargeError: 소리가 한도보다 길 때
        @raises EngineNotReadyError: 엔진이 준비되지 않았을 때
        @raises EngineRunError: 엔진이 처리하지 못했을 때
        """
        # 1) 소리를 한도 안에서 모읍니다.
        max_bytes = int(self._max_audio_seconds * sample_rate) * PCM_SAMPLE_BYTES
        audio = bytearray()
        async for chunk in chunks:
            audio.extend(chunk)
            if len(audio) > max_bytes:
                raise RequestTooLargeError

        # 2) 표본 하나가 못 되는 자투리는 버립니다. 소리가 없으면 엔진을 부르지 않습니다.
        usable_bytes = len(audio) - len(audio) % PCM_SAMPLE_BYTES
        if usable_bytes == 0:
            return Transcription(text="")
        pcm = bytes(audio[:usable_bytes])

        # 3) 엔진에 넘기고, 글의 앞뒤 빈칸과 신뢰도의 범위를 다듬습니다.
        result = await self._runner.run(lambda engine: engine.transcribe(pcm, sample_rate))
        confidence = result.confidence
        if confidence is not None:
            confidence = min(1.0, max(0.0, confidence))
        return Transcription(text=result.text.strip(), confidence=confidence)
