"""
@file restart_policy.py
@description 프로세스 감시(SCH-WATCH-03) — 멈춘 실행 단위를 언제 다시 띄울지 정하는 정책입니다.
@module scheduler.watch.restart_policy

처음에는 곧바로 다시 띄우고, 실패가 이어지면 간격을 두 배씩 늘립니다. 정해진 시간 안에
정해진 횟수만큼 실패하면 사용자에게 알리고 한동안 쉽니다(PW-07).
"""

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class RestartPolicy:
    """
    재시작 정책의 값.

    @param min_delay_seconds: 첫 재시작까지의 간격
    @param max_delay_seconds: 간격의 위쪽 한계
    @param max_failures: 이 횟수만큼 실패하면 포기하고 알립니다.
    @param failure_window_seconds: 실패를 세는 시간 범위이자 포기한 뒤 쉬는 시간
    """

    min_delay_seconds: float
    max_delay_seconds: float
    max_failures: int
    failure_window_seconds: float


@dataclass(frozen=True)
class RestartDecision:
    """
    실패 한 번에 대한 판단.

    @param delay_seconds: 다시 띄우기 전에 기다릴 시간
    @param gave_up: 반복 실패로 판단해 사용자에게 알려야 하면 True
    @param failure_count: 시간 범위 안의 실패 횟수
    """

    delay_seconds: float
    gave_up: bool
    failure_count: int


class RestartTracker:
    """실행 단위 하나의 실패 기록을 들고 다음 재시작을 판단합니다."""

    def __init__(self, policy: RestartPolicy) -> None:
        self._policy = policy
        self._failure_times: deque[float] = deque()

    def record_failure(self, now: float) -> RestartDecision:
        """
        실패를 기록하고 다음 재시작을 판단합니다.

        @param now: 단조 증가 시계의 현재 값(초)
        @returns: 기다릴 시간과 포기 여부
        """
        # 시간 범위를 벗어난 오래된 실패는 버립니다.
        window_start = now - self._policy.failure_window_seconds
        while self._failure_times and self._failure_times[0] < window_start:
            self._failure_times.popleft()

        self._failure_times.append(now)
        failure_count = len(self._failure_times)

        # 반복 실패: 알리고 시간 범위만큼 쉰 뒤 처음부터 다시 셉니다.
        if failure_count >= self._policy.max_failures:
            self._failure_times.clear()
            return RestartDecision(
                delay_seconds=self._policy.failure_window_seconds,
                gave_up=True,
                failure_count=failure_count,
            )

        delay_seconds = min(
            self._policy.max_delay_seconds,
            self._policy.min_delay_seconds * (2 ** (failure_count - 1)),
        )
        return RestartDecision(
            delay_seconds=delay_seconds, gave_up=False, failure_count=failure_count
        )
