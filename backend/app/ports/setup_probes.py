"""
@file setup_probes.py
@description port — 첫 설정의 점검이 이 PC와 음성 서버를 살피는 쪽의 인터페이스입니다(UI-18, 규칙 7).
@module backend.app.ports.setup_probes
"""

from enum import StrEnum
from typing import Protocol

from shared.protocol.speech_link import SpeechEngineState


class SpeechServerKind(StrEnum):
    """상태를 물을 음성 서버."""

    STT = "stt"  # 음성 인식 서버(EU-06)
    TTS = "tts"  # 음성 합성 서버(EU-07)


class SpeechServerProbe(Protocol):
    """음성 서버가 모델을 올렸는지 묻는 쪽의 인터페이스(IF-07)."""

    async def read_state(self, server: SpeechServerKind) -> SpeechEngineState | None:
        """
        서버 하나의 상태를 묻습니다. 예외를 내지 않습니다.

        @param server: 물을 서버
        @returns: 엔진의 상태. 서버에 닿지 못했거나 답을 읽지 못했으면 None
        """
        ...

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        ...


class ChromeLocator(Protocol):
    """웹 검색과 사이트 열기에 쓸 Chrome이 있는지 알아보는 쪽의 인터페이스."""

    async def is_installed(self) -> bool:
        """
        쓸 수 있는 Chrome이 이 PC에 있는지 알아봅니다. 예외를 내지 않습니다.

        @returns: 있으면 True
        """
        ...
