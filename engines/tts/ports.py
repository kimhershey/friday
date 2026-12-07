"""
@file ports.py
@description 음성 합성 서버 — 음성 합성 엔진의 약속입니다. 모델을 돌리는 구현은 어댑터가 맡습니다.
@module engines.tts.ports
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Synthesis:
    """
    음성 합성의 결과.

    @param audio: 16비트 정수, 한 채널의 PCM 소리
    @param sample_rate: 표본 주파수(Hz)
    """

    audio: bytes
    sample_rate: int


class SynthesisEngine(Protocol):
    """음성 합성 엔진. 모든 메서드는 끝날 때까지 돌아오지 않으며, 서버가 따로 도는 스레드에서 부릅니다."""

    def load(self) -> None:
        """
        모델을 올립니다.

        @raises EngineLoadError: 올리지 못했을 때
        """
        ...

    def synthesize(self, text: str, speed: float) -> Synthesis:
        """
        문장 하나를 소리로 바꿉니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 빠르기의 배수(1이 설정한 보통 빠르기)
        @returns: 소리와 표본 주파수
        @raises EngineRunError: 처리하지 못했을 때
        """
        ...

    def close(self) -> None:
        """모델을 내립니다."""
        ...
