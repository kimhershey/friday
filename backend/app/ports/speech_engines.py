"""
@file speech_engines.py
@description 인터페이스 — 말을 글로 바꾸는 음성 인식과 글을 소리로 바꾸는 음성 합성의 약속입니다(IF-07, 규칙 7).
@module backend.app.ports.speech_engines
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol


class SpeechEngineError(Exception):
    """음성 인식 서버나 음성 합성 서버가 일을 해 주지 못했을 때의 오류."""


@dataclass(frozen=True)
class Transcript:
    """
    음성 인식의 결과.

    @param text: 알아들은 글. 말이 없었으면 빈 글
    @param confidence: 인식 신뢰도(0~1). 엔진이 알려 주지 않으면 None
    """

    text: str
    confidence: float | None = None


@dataclass(frozen=True)
class SynthesizedSpeech:
    """
    음성 합성의 결과.

    @param audio: 16비트 정수, 한 채널의 PCM 소리
    @param sample_rate: 표본 주파수(Hz)
    """

    audio: bytes
    sample_rate: int


class SpeechRecognizer(Protocol):
    """음성 인식 쪽의 인터페이스(SVC-VOICE-04)."""

    async def transcribe(self, audio: AsyncIterator[bytes], *, sample_rate: int) -> Transcript:
        """
        말 하나의 소리를 글로 바꿉니다. 소리는 말하는 도중에 조각으로 이어서 옵니다.

        @param audio: 16비트 정수, 한 채널의 PCM 소리 조각
        @param sample_rate: 표본 주파수(Hz)
        @raises SpeechEngineError 서버에 접속할 수 없거나 인식하지 못했을 때
        """
        ...

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        ...


class SpeechSynthesizer(Protocol):
    """음성 합성 쪽의 인터페이스(SVC-VOICE-05)."""

    async def synthesize(self, text: str, *, speed: float = 1.0) -> SynthesizedSpeech:
        """
        문장 하나를 음성으로 만듭니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 속도의 배수(1이 보통)
        @raises SpeechEngineError 서버에 접속할 수 없거나 만들지 못했을 때
        """
        ...

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        ...
