"""
@file modes.py
@description 실행 루프(HRN-LOOP-02) — 실행 모드와, 모드마다 다른 한도를 고르는 규칙입니다.
@module harness.loop.modes
"""

from dataclasses import dataclass
from enum import StrEnum

from harness.spec import LoopLimits


class ExecutionMode(StrEnum):
    """턴을 돌리는 방식."""

    VOICE_CHAT = "voice_chat"  # 음성 대화
    SCREEN_CHAT = "screen_chat"  # 화면 대화
    TASK = "task"  # 긴 작업의 한 단계
    UNATTENDED = "unattended"  # 무인 예약
    SCREEN_CONTROL = "screen_control"  # 화면 조작


_CHAT_MODES = frozenset({ExecutionMode.VOICE_CHAT, ExecutionMode.SCREEN_CHAT})


@dataclass(frozen=True)
class ModeLimits:
    """
    모드 하나에 적용하는 한도.

    @param max_model_calls: 한 턴(작업은 한 단계)의 모델 호출 수
    @param max_seconds: 한 턴의 전체 시간. 제한이 없으면 None
    """

    max_model_calls: int
    max_seconds: float | None


def limits_for(mode: ExecutionMode, limits: LoopLimits) -> ModeLimits:
    """
    실행 모드에 맞는 한도를 고릅니다.

    전체 시간 제한은 음성 대화에만 둡니다. 화면 대화는 긴 답을 끝까지 적어야 하고,
    작업은 단계마다 모델 호출 수로 묶습니다.

    @param mode: 실행 모드
    @param limits: 실행 명세의 반복 한도
    """
    if mode in _CHAT_MODES:
        max_seconds = limits.chat_turn_seconds if mode is ExecutionMode.VOICE_CHAT else None
        return ModeLimits(max_model_calls=limits.chat_model_calls, max_seconds=max_seconds)
    return ModeLimits(max_model_calls=limits.task_model_calls, max_seconds=None)
