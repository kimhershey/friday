"""
@file service.py
@description 음성 합성 서버 — 문장을 엔진에 넘기고, 받은 소리가 규약에 맞는지 확인합니다.
@module engines.tts.service
"""

from engines.runtime import EngineRunError, EngineRunner
from engines.tts.ports import Synthesis, SynthesisEngine
from shared.domain.voice import PCM_SAMPLE_BYTES, SAMPLE_RATE_MAX, SAMPLE_RATE_MIN


class SynthesisService:
    """음성 합성의 업무 로직."""

    def __init__(self, runner: EngineRunner[SynthesisEngine]) -> None:
        """
        @param runner: 음성 합성 엔진의 실행기
        """
        self._runner = runner

    async def synthesize(self, text: str, speed: float) -> Synthesis:
        """
        문장 하나를 소리로 바꿉니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 빠르기의 배수(1이 설정한 보통 빠르기)
        @returns: 소리와 표본 주파수
        @raises EngineNotReadyError: 엔진이 준비되지 않았을 때
        @raises EngineRunError: 엔진이 처리하지 못했거나 준 소리가 규약과 다를 때
        """
        result = await self._runner.run(lambda engine: engine.synthesize(text, speed))

        # 틀린 소리를 내보내면 재생할 때 잡음이 납니다. 여기서 막습니다.
        is_audio_valid = bool(result.audio) and len(result.audio) % PCM_SAMPLE_BYTES == 0
        if not is_audio_valid:
            raise EngineRunError("엔진이 준 소리의 모양이 규약과 다릅니다")
        if not SAMPLE_RATE_MIN <= result.sample_rate <= SAMPLE_RATE_MAX:
            raise EngineRunError("엔진이 준 소리의 표본 주파수가 범위를 벗어났습니다")
        return result
