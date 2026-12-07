"""
@file ports.py
@description 소리(HST-AUD) — 마이크, 스피커, 다른 프로그램의 음량의 약속입니다. 장치를 다루는 구현은 어댑터가 맡습니다.
@module agent.audio.ports

소리는 16비트 정수, 한 채널, 리틀 엔디언(PCM)으로 주고받습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


class AudioDeviceError(Exception):
    """소리 장치를 열지 못했거나 쓰는 도중에 장치가 사라졌을 때의 오류."""


class Microphone(Protocol):
    """마이크 입력. 반향을 없앤 뒤의 소리를 토막으로 내줍니다(HST-AUD-01, HST-AUD-03)."""

    @property
    def sample_rate(self) -> int:
        """내주는 소리의 표본 주파수(Hz)."""
        ...

    async def read(self) -> bytes:
        """
        소리 한 토막을 받습니다. 토막의 길이는 30ms쯤으로 늘 같습니다.

        @returns: PCM 소리
        @raises AudioDeviceError: 장치를 쓸 수 없을 때
        """
        ...


class Speaker(Protocol):
    """스피커 출력(HST-AUD-02)."""

    async def play(self, audio: bytes, sample_rate: int) -> None:
        """
        소리 한 토막을 냅니다. 그 소리가 날 즈음에 돌아오도록 장치의 버퍼를 짧게 둡니다.

        @param audio: PCM 소리
        @param sample_rate: 표본 주파수(Hz)
        @raises AudioDeviceError: 장치를 쓸 수 없을 때
        """
        ...

    async def flush(self) -> None:
        """건넨 소리가 모두 날 때까지 기다립니다."""
        ...

    async def stop(self) -> None:
        """아직 나지 않은 소리를 버리고 바로 조용히 합니다. 기다리던 `play`와 `flush`는 곧 돌아옵니다."""
        ...


class EchoEngine(Protocol):
    """
    반향 제거 엔진(HST-AUD-03). 16kHz, 10ms(160표본), 16비트 한 채널의 토막만 받습니다.

    스피커 쪽과 마이크 쪽의 토막을 같은 빠르기로 받아, 마이크 소리에 섞인 스피커의 소리를 지웁니다.
    """

    def render(self, frame: bytes) -> None:
        """
        스피커로 나가는 소리 한 토막을 알립니다.

        @param frame: 10ms의 PCM
        """
        ...

    def capture(self, frame: bytes) -> bytes:
        """
        마이크의 소리 한 토막에서 스피커의 소리를 지웁니다.

        @param frame: 10ms의 PCM
        @returns: 같은 길이의 PCM
        """
        ...


@dataclass(frozen=True)
class ProgramSound:
    """
    다른 프로그램 하나가 내는 소리.

    @param key: 프로그램의 소리를 가리키는 값. 그 프로그램을 껐다 켜도 같습니다.
    @param volume: 그 프로그램의 음량(0~1)
    @param is_playing: 지금 소리를 내고 있는지
    """

    key: str
    volume: float
    is_playing: bool


class ProgramVolumes(Protocol):
    """다른 프로그램들의 음량(VR-17). 프라이데이가 내는 소리는 들어 있지 않습니다. 부르는 동안 스레드를 붙잡습니다."""

    def read(self) -> list[ProgramSound]:
        """
        소리를 낸 적이 있는 다른 프로그램들의 음량을 읽습니다.

        @returns: 프로그램마다의 음량
        @raises OSError: 읽지 못했을 때
        """
        ...

    def write(self, volumes: Mapping[str, float]) -> None:
        """
        프로그램들의 음량을 바꿉니다. 지금 없는 프로그램은 건너뜁니다.

        @param volumes: 프로그램을 가리키는 값마다의 새 음량(0~1)
        @raises OSError: 바꾸지 못했을 때
        """
        ...
