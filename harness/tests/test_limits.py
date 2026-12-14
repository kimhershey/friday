"""
@file test_limits.py
@description 한계 계수기(HRN-LOOP-03)가 모델 호출, 시간, 도구 호출의 반복을 세는지 확인합니다.
@module harness.tests.test_limits
"""

from harness.loop.limits import LimitTracker
from harness.loop.modes import ExecutionMode, limits_for
from harness.loop.trace import StopReason
from harness.messages import ToolCall
from harness.spec import LoopLimits
from harness.tests.support import FakeClock


def _call(name: str, **arguments: object) -> ToolCall:
    return ToolCall(id="call", name=name, arguments=arguments)


def _tracker(
    limits: LoopLimits, mode: ExecutionMode = ExecutionMode.SCREEN_CHAT, step: float = 0.0
) -> LimitTracker:
    return LimitTracker(
        mode_limits=limits_for(mode, limits), limits=limits, clock=FakeClock(step_seconds=step)
    )


def test_modes_pick_their_own_limits() -> None:
    limits = LoopLimits()

    assert limits_for(ExecutionMode.VOICE_CHAT, limits).max_model_calls == 6
    assert limits_for(ExecutionMode.VOICE_CHAT, limits).max_seconds == 60.0
    assert limits_for(ExecutionMode.SCREEN_CHAT, limits).max_seconds is None
    assert limits_for(ExecutionMode.TASK, limits).max_model_calls == 15
    assert limits_for(ExecutionMode.UNATTENDED, limits).max_seconds is None


def test_model_calls_are_counted() -> None:
    tracker = _tracker(LoopLimits(chat_model_calls=2))

    assert tracker.before_model_call() is None
    assert tracker.before_model_call() is None
    assert tracker.before_model_call() is StopReason.MODEL_CALL_LIMIT


def test_voice_turn_has_a_time_limit() -> None:
    tracker = _tracker(LoopLimits(chat_turn_seconds=1.0), ExecutionMode.VOICE_CHAT, step=0.6)

    assert tracker.before_model_call() is None
    assert tracker.before_model_call() is StopReason.TIME_LIMIT


def test_same_call_is_stopped_after_the_limit() -> None:
    tracker = _tracker(LoopLimits(same_call_repeats=3))
    call = _call("clock", zone="서울")

    assert [tracker.before_tool_call(call) for _ in range(3)] == [None, None, None]
    assert tracker.before_tool_call(call) is StopReason.REPEATED_TOOL_CALL


def test_argument_order_does_not_hide_a_repeat() -> None:
    tracker = _tracker(LoopLimits(same_call_repeats=1))

    assert tracker.before_tool_call(_call("search", query="날씨", limit=3)) is None
    assert (
        tracker.before_tool_call(_call("search", limit=3, query="날씨"))
        is StopReason.REPEATED_TOOL_CALL
    )


def test_repeating_sequence_warns_first_then_stops() -> None:
    tracker = _tracker(LoopLimits(same_call_repeats=10))
    first = _call("read", page=1)
    second = _call("read", page=2)

    assert tracker.before_tool_call(first) is None
    assert tracker.before_tool_call(second) is None
    assert tracker.before_tool_call(first) is None
    assert not tracker.take_repeat_warning()

    # 같은 순서가 한 번 되풀이되면 경고만 붙입니다.
    assert tracker.before_tool_call(second) is None
    assert tracker.take_repeat_warning()
    assert not tracker.take_repeat_warning()

    # 경고 뒤에도 되풀이하면 멈춥니다.
    assert tracker.before_tool_call(first) is StopReason.REPEATED_TOOL_CALL


def test_format_error_gets_one_retry() -> None:
    tracker = _tracker(LoopLimits(format_retries=1))

    assert tracker.allow_format_retry()
    assert not tracker.allow_format_retry()


def test_only_a_call_that_succeeded_is_remembered() -> None:
    tracker = _tracker(LoopLimits())
    failed = _call("open_program", program="메모장")
    other = _call("open_program", program="계산기")

    tracker.record_result(failed, is_error=True)
    tracker.record_result(other, is_error=False)

    # 실패한 호출은 다시 해도 되고, 성공한 호출은 같은 인자일 때만 이미 한 것으로 봅니다.
    assert not tracker.has_succeeded(failed)
    assert tracker.has_succeeded(_call("open_program", program="계산기"))


def test_a_repeatable_call_is_not_remembered_even_when_it_succeeded() -> None:
    tracker = _tracker(LoopLimits())
    click = _call("browser_click", element=1)

    # 지금 페이지에 따라 하는 일이 달라지는 조작과 조회는 성공했어도 다시 실행합니다.
    tracker.record_result(click, is_error=False, is_repeatable=True)

    assert not tracker.has_succeeded(click)
