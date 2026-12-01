"""
@file ports.py
@description 호출과 듣기(HST-WAKE) — 호출어 감지와 말소리 감지의 약속입니다. 모델을 돌리는 구현은 어댑터가 맡습니다.
@module agent.wake.ports

두 감지기 모두 마이크의 토막을 차례대로 받습니다. 토막 하나를 몇 ms 안에 처리해야 합니다.
"""

from typing import Protocol


class WakeWordDetector(Protocol):
    """호출어 감지(HST-WAKE-01). 소리를 저장하거나 밖으로 보내지 않습니다(NF-07)."""

    def detect(self, frame: bytes) -> bool:
        """
        토막 하나를 받아, 이 토막에서 호출어가 끝났는지 알려 줍니다.

        @param frame: 마이크의 PCM 토막
        @returns: 호출어를 들었으면 True. 한 번 부른 것에 한 번만 True를 냅니다.
        """
        ...

    def reset(self) -> None:
        """지금까지 들은 것을 잊습니다."""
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
