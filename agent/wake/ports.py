"""
@file ports.py
@description 호출과 듣기(HST-WAKE) — 호출어 감지와 말소리 감지의 약속입니다. 모델을 돌리는 구현은 어댑터가 맡습니다.
@module agent.wake.ports

두 감지기 모두 마이크의 토막을 차례대로 받습니다. 토막 하나를 몇 ms 안에 처리해야 합니다.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class WakeHit:
    """
    호출어를 들었을 때 감지기가 함께 알려 주는 것.

    호출어가 끝나자마자 알아채는 감지기는 비워 둡니다. 알아채는 데 시간이 걸리는 감지기는
    그동안 이어진 말이 잘리지 않게, 호출어가 든 말의 처음부터 지금 토막까지의 소리를 담아 줍니다.

    @param audio: 호출어가 든 말의 처음부터 지금 토막까지의 PCM 소리. 없으면 빈 값
    @param seconds: 그 소리의 길이(초)
    @param has_more_speech: 호출어 뒤에 말이 이어졌는지. 호출만 한 것이면 False(VR-03)
    """

    audio: bytes = b""
    seconds: float = 0.0
    has_more_speech: bool = False


class WakeWordDetector(Protocol):
    """호출어 감지(HST-WAKE-01). 호출어를 듣기 전의 소리는 저장하지도 내주지도 않습니다(NF-07)."""

    def detect(self, frame: bytes) -> WakeHit | None:
        """
        토막 하나를 받아, 호출어를 들었는지 알려 줍니다.

        @param frame: 마이크의 PCM 토막
        @returns: 호출어를 들었으면 그 결과, 아니면 None. 한 번 부른 것에 한 번만 냅니다.
        """
        ...

    def reset(self) -> None:
        """지금까지 들은 것을 잊습니다."""
        ...

    @property
    def is_ready(self) -> bool:
        """호출어를 가릴 준비가 됐는지. 처음 켰을 때 모델을 읽는 동안은 False입니다."""
        ...


class SpeechDetector(Protocol):
    """말소리 감지(HST-WAKE-02). 토막마다 말소리인지 아닌지만 가립니다."""

    def is_speech(self, frame: bytes) -> bool:
        """
        토막 하나가 말소리인지 알려 줍니다.

        @param frame: 마이크의 PCM 토막
        @returns: 말소리면 True
        """
        ...

    def reset(self) -> None:
        """지금까지 들은 것을 잊습니다."""
        ...
