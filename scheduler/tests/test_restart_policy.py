"""
@file test_restart_policy.py
@description 재시작 정책(SCH-WATCH-03)이 간격을 늘리고 반복 실패를 판단하는지 확인합니다.
@module scheduler.tests.test_restart_policy
"""

from scheduler.watch.restart_policy import RestartPolicy, RestartTracker

_POLICY = RestartPolicy(
    min_delay_seconds=1.0,
    max_delay_seconds=15.0,
    max_failures=5,
    failure_window_seconds=300.0,
)


def test_delay_doubles_until_give_up() -> None:
    tracker = RestartTracker(_POLICY)

    decisions = [tracker.record_failure(now=float(index)) for index in range(5)]

    assert [decision.delay_seconds for decision in decisions[:4]] == [1.0, 2.0, 4.0, 8.0]
    assert not any(decision.gave_up for decision in decisions[:4])
    assert decisions[4].gave_up
    assert decisions[4].failure_count == 5
    assert decisions[4].delay_seconds == 300.0


def test_delay_is_capped() -> None:
    policy = RestartPolicy(
        min_delay_seconds=4.0,
        max_delay_seconds=10.0,
        max_failures=10,
        failure_window_seconds=300.0,
    )
    tracker = RestartTracker(policy)

    delays = [tracker.record_failure(now=float(index)).delay_seconds for index in range(4)]

    assert delays == [4.0, 8.0, 10.0, 10.0]


def test_old_failures_are_forgotten() -> None:
    tracker = RestartTracker(_POLICY)
    for index in range(4):
        tracker.record_failure(now=float(index))

    decision = tracker.record_failure(now=1000.0)

    assert not decision.gave_up
    assert decision.failure_count == 1
    assert decision.delay_seconds == 1.0


def test_counting_restarts_after_give_up() -> None:
    tracker = RestartTracker(_POLICY)
    for index in range(5):
        tracker.record_failure(now=float(index))

    decision = tracker.record_failure(now=6.0)

    assert not decision.gave_up
    assert decision.failure_count == 1


def test_default_delays_fit_recovery_requirement() -> None:
    # PW-07: 강제 종료 뒤 30초 안에 복구. 재시작 사이의 간격은 한 번도 30초를 넘지 않아야 합니다.
    tracker = RestartTracker(_POLICY)

    delays = [tracker.record_failure(now=float(index)).delay_seconds for index in range(4)]

    assert max(delays) < 30.0
