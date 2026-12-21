"""
@file speech_gate.py
@description 호출과 듣기(HST-WAKE-02) — 토막마다의 말소리 판정을 모아 말의 시작과 끝을 정합니다.
@module agent.wake.speech_gate

말소리가 잠깐 끊기거나 잡음이 한 토막 섞여도 흔들리지 않도록, 말소리가 일정 시간 이어져야
시작으로 보고 조용함이 일정 시간 이어져야 끝으로 봅니다.
"""

from enum import StrEnum


class GateChange(StrEnum):
    """말의 시작과 끝."""

    OPENED = "opened"
    CLOSED = "closed"


class SpeechGate:
    """말이 이어지는 구간을 가리는 문."""

    def __init__(self, *, start_seconds: float, end_seconds: float) -> None:
        """
        @param start_seconds: 말소리가 이만큼 이어지면 말이 시작된 것으로 봅니다.
        @param end_seconds: 조용함이 이만큼 이어지면 말이 끝난 것으로 봅니다.
        """
        self._start_seconds = start_seconds
        self._end_seconds = end_seconds
        self._is_open = False
        # 지금 상태와 반대인 판정이 이어진 시간.
        self._opposite_seconds = 0.0
        # 말하는 중에 끊기지 않고 지나간 가장 최근 쉼의 길이. 꺼내 가면 비웁니다.
        self._passed_pause_seconds = 0.0

    @property
    def is_open(self) -> bool:
        """지금 말이 이어지는 중인지."""
        return self._is_open

    @property
    def end_seconds(self) -> float:
        """조용함이 이만큼 이어지면 말이 끝난 것으로 봅니다."""
        return self._end_seconds

    def set_end_seconds(self, seconds: float) -> None:
        """
        말 끝으로 보는 조용함의 길이를 바꿉니다. 다음 토막부터 따릅니다.

        @param seconds: 새 길이(초)
        """
        self._end_seconds = seconds

    def take_passed_pause(self) -> float:
        """
        말하는 중에 끊기지 않고 지나간 쉼의 길이를 꺼냅니다. 한 번 꺼내면 비웁니다.

        @returns: 쉼의 길이(초). 새로 지나간 쉼이 없으면 0
        """
        seconds = self._passed_pause_seconds
        self._passed_pause_seconds = 0.0
        return seconds

    def reset(self) -> None:
        """말이 없는 상태로 되돌립니다. 이어지던 말은 처음부터 다시 셉니다."""
        self._is_open = False
        self._opposite_seconds = 0.0
        self._passed_pause_seconds = 0.0

    def update(self, is_speech: bool, seconds: float) -> GateChange | None:
        """
        토막 하나의 판정을 더합니다.

        @param is_speech: 이 토막이 말소리인지
        @param seconds: 토막의 길이(초)
        @returns: 이 토막에서 말이 시작됐거나 끝났으면 그 변화, 아니면 None
        """
        # 1) 지금 상태와 같은 판정이면 세던 것을 지웁니다. 말하는 중이었으면 지나간 쉼을 적어 둡니다.
        if is_speech == self._is_open:
            if self._is_open and self._opposite_seconds > 0:
                self._passed_pause_seconds = self._opposite_seconds
            self._opposite_seconds = 0.0
            return None

        # 2) 반대 판정이 충분히 이어졌는지 봅니다.
        self._opposite_seconds += seconds
        needed_seconds = self._end_seconds if self._is_open else self._start_seconds
        if self._opposite_seconds < needed_seconds:
            return None

        # 3) 상태를 바꿉니다.
        self._is_open = not self._is_open
        self._opposite_seconds = 0.0
        return GateChange.OPENED if self._is_open else GateChange.CLOSED
