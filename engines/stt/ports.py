"""
@file ports.py
@description 음성 인식 서버 — 음성 인식 엔진의 약속입니다. 모델을 돌리는 구현은 어댑터가 맡습니다.
@module engines.stt.ports
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Transcription:
    """
    음성 인식의 결과.

    @param text: 알아들은 글. 말이 없었으면 빈 글
    @param confidence: 인식 신뢰도(0~1). 엔진이 알려 주지 않으면 None
    """

    text: str
    confidence: float | None = None


class TranscriptionEngine(Protocol):
    """음성 인식 엔진. 모든 메서드는 끝날 때까지 돌아오지 않으며, 서버가 따로 도는 스레드에서 부릅니다."""

    def load(self) -> None:
        """
        모델을 올립니다.

        @raises EngineLoadError: 올리지 못했을 때
        """
        ...

    def transcribe(self, audio: bytes, sample_rate: int) -> Transcription:
        """
        말 하나의 소리를 글로 바꿉니다.

        @param audio: 16비트 정수, 한 채널의 PCM 소리
        @param sample_rate: 표본 주파수(Hz)
        @returns: 알아들은 글과 신뢰도
        @raises EngineRunError: 처리하지 못했을 때
        """
        ...

    def close(self) -> None:
        """모델을 내립니다."""
        ...
