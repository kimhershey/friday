"""
@file limits.py
@description 실행 루프(HRN-LOOP-03) — 한 턴 안에서 모델 호출과 도구 호출이 한도를 넘는지 셉니다.
@module harness.loop.limits

모델이 같은 일을 되풀이하며 헤매는 것을 막습니다. 한도에 닿으면 턴 실행기가 멈추고 보고합니다.
"""

import json
from collections import Counter
from collections.abc import Callable

from harness.loop.modes import ModeLimits
from harness.loop.trace import StopReason
from harness.messages import ToolCall
from harness.spec import LoopLimits


def _signature(call: ToolCall) -> str:
    """도구 이름과 인자가 같으면 같은 글이 되는 서명을 만듭니다."""
    arguments = json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)
    return f"{call.name}:{arguments}"


class LimitTracker:
    """
    한 턴의 한도를 세는 계수기.

    @param mode_limits: 실행 모드에 맞춘 한도(모델 호출 수, 전체 시간)
    @param limits: 실행 명세의 반복 한도
    @param clock: 흐른 시간을 재는 시계(초). 테스트에서 바꿔 끼웁니다.
    """

    def __init__(
        self, *, mode_limits: ModeLimits, limits: LoopLimits, clock: Callable[[], float]
    ) -> None:
        self._mode_limits = mode_limits
        self._limits = limits
        self._clock = clock
        self._started = clock()
        self._model_calls = 0
        self._format_errors = 0
        self._length_continuations = 0
        self._call_counts: Counter[str] = Counter()
        self._recent_calls: list[str] = []
        self._sequence_warned = False
        self._warning_pending = False
        # 이번 턴에 성공한 호출의 서명. 같은 호출은 실패했을 때만 다시 실행합니다.
        self._succeeded: set[str] = set()

    @property
    def elapsed_seconds(self) -> float:
        """턴을 시작한 뒤 흐른 시간."""
        return self._clock() - self._started

    def before_model_call(self) -> StopReason | None:
        """
        모델을 부르기 전에 한도를 확인하고 호출 수를 하나 올립니다.

        @returns 멈춰야 하면 그 까닭, 불러도 되면 None
        """
        max_seconds = self._mode_limits.max_seconds
        if max_seconds is not None and self.elapsed_seconds >= max_seconds:
            return StopReason.TIME_LIMIT
        if self._model_calls >= self._mode_limits.max_model_calls:
            return StopReason.MODEL_CALL_LIMIT
        self._model_calls += 1
        return None

    def is_over_time(self) -> bool:
        """전체 시간 제한을 넘었는지 봅니다. 답을 받는 도중에 확인합니다."""
        max_seconds = self._mode_limits.max_seconds
        return max_seconds is not None and self.elapsed_seconds >= max_seconds

    def allow_format_retry(self) -> bool:
        """
        도구 호출의 형식 오류를 한 번 더 시도해도 되는지 봅니다.

        @returns 다시 시도해도 되면 True
        """
        self._format_errors += 1
        return self._format_errors <= self._limits.format_retries

    def allow_length_continuation(self) -> bool:
        """
        출력 한도에서 끊긴 답을 한 번 더 이어 쓰게 해도 되는지 봅니다.

        @returns 이어 쓰게 해도 되면 True
        """
        self._length_continuations += 1
        return self._length_continuations <= self._limits.length_continuations

    def _is_repeating_sequence(self) -> bool:
        """최근 호출에서 같은 순서(2~3개의 호출)가 되풀이되는지 봅니다."""
        window = self._recent_calls[-self._limits.repeat_window :]
        for length in (2, 3):
            if len(window) < length * 2:
                continue
            if window[-length:] == window[-length * 2 : -length]:
                return True
        return False

    def before_tool_call(self, call: ToolCall) -> StopReason | None:
        """
        도구를 부르기 전에 같은 호출의 반복을 확인합니다.

        @param call: 모델이 요청한 도구 호출
        @returns 멈춰야 하면 그 까닭, 불러도 되면 None
        """
        signature = _signature(call)
        self._call_counts[signature] += 1
        self._recent_calls.append(signature)

        if self._call_counts[signature] > self._limits.same_call_repeats:
            return StopReason.REPEATED_TOOL_CALL
        # 같은 순서의 반복: 처음에는 경고만 붙이고, 또 되풀이하면 멈춥니다.
        if self._is_repeating_sequence():
            if self._sequence_warned:
                return StopReason.REPEATED_TOOL_CALL
            self._sequence_warned = True
            self._warning_pending = True
        return None

    def has_succeeded(self, call: ToolCall) -> bool:
        """
        같은 도구를 같은 인자로 이번 턴에 이미 불러 성공했는지 봅니다.

        @param call: 모델이 요청한 도구 호출
        @returns 성공한 적이 있으면 True. 그러면 다시 실행하지 않습니다.
        """
        return _signature(call) in self._succeeded

    def record_result(self, call: ToolCall, *, is_error: bool, is_repeatable: bool = False) -> None:
        """
        도구 호출의 결과를 적어 둡니다. 성공한 호출만 다시 실행하지 않도록 기억합니다.

        @param call: 실행한 도구 호출
        @param is_error: 실패했는지
        @param is_repeatable: 성공했어도 같은 호출을 다시 실행해도 되는지(조회, 지금 화면에 따른 조작)
        """
        if is_error or is_repeatable:
            return
        self._succeeded.add(_signature(call))

    def take_repeat_warning(self) -> bool:
        """
        반복 경고를 도구 결과에 붙여야 하는지 보고, 붙일 차례면 표시를 지웁니다.

        @returns 이번 도구 결과에 경고를 붙여야 하면 True
        """
        pending = self._warning_pending
        self._warning_pending = False
        return pending
