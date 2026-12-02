"""
@file test_power_control.py
@description 전원 제어(HST-CTL-05)가 잠금은 바로, 그 밖의 동작은 답한 뒤에 하고, 못 하는 것을 못 한다고 알리는지 확인합니다(PW-01).
@module agent.tests.test_power_control

운영체제 노릇은 가짜 구현이 합니다. 실제 PC를 잠그거나 끄지 않습니다.
"""

import asyncio
import logging

import pytest

from agent.control.ports import ControlError
from agent.control.power_control import PowerControl
from agent.tests.power_fakes import FakePower
from shared.protocol.host_control import ControlErrorCode, PowerAction, PowerArguments

_GRACE_SECONDS = 8.0
_LATER_ACTIONS = [
    PowerAction.SLEEP,
    PowerAction.HIBERNATE,
    PowerAction.SHUTDOWN,
    PowerAction.RESTART,
]


class _Gate:
    """테스트가 열어 줄 때까지 기다리는 가짜 대기. 기다리라고 한 시간을 적어 둡니다."""

    def __init__(self) -> None:
        self.waited: list[float] = []
        self._opened = asyncio.Event()

    async def sleep(self, seconds: float) -> None:
        self.waited.append(seconds)
        await self._opened.wait()

    def open(self) -> None:
        self._opened.set()


@pytest.fixture
def system() -> FakePower:
    return FakePower()


@pytest.fixture
def gate() -> _Gate:
    return _Gate()


@pytest.fixture
def power(system: FakePower, gate: _Gate) -> PowerControl:
    return PowerControl(system, grace_seconds=_GRACE_SECONDS, sleep=gate.sleep)


def _ask(action: PowerAction) -> PowerArguments:
    return PowerArguments(action=action)


async def test_lock_happens_at_once(power: PowerControl, system: FakePower, gate: _Gate) -> None:
    result = await power.run(_ask(PowerAction.LOCK))

    assert (result.action, result.delay_seconds) == (PowerAction.LOCK, 0)
    assert system.performed == [PowerAction.LOCK]
    assert gate.waited == []


@pytest.mark.parametrize("action", _LATER_ACTIONS)
async def test_other_actions_answer_first_and_act_after_the_grace(
    power: PowerControl, system: FakePower, gate: _Gate, action: PowerAction
) -> None:
    result = await power.run(_ask(action))
    await asyncio.sleep(0)

    # 답은 먼저 나가고, 틈이 지나기 전에는 아무것도 하지 않습니다.
    assert (result.action, result.delay_seconds) == (action, _GRACE_SECONDS)
    assert gate.waited == [_GRACE_SECONDS]
    assert system.performed == []

    gate.open()
    await power.settle()

    assert system.performed == [action]


@pytest.mark.parametrize(
    ("action", "words"),
    [
        (PowerAction.SLEEP, "절전을 쓸 수 없습니다"),
        (PowerAction.HIBERNATE, "최대 절전이 꺼져 있을 수 있습니다"),
    ],
)
async def test_what_this_pc_cannot_do_is_refused_before_anything_happens(
    power: PowerControl, system: FakePower, gate: _Gate, action: PowerAction, words: str
) -> None:
    system.unsupported = {action}

    with pytest.raises(ControlError, match=words) as raised:
        await power.run(_ask(action))

    assert raised.value.code is ControlErrorCode.UNSUPPORTED
    assert gate.waited == []
    assert system.performed == []


async def test_a_second_action_is_not_taken_while_one_is_waiting(
    power: PowerControl, system: FakePower, gate: _Gate
) -> None:
    await power.run(_ask(PowerAction.SHUTDOWN))

    # 끄기를 기다리는 중에 온 다른 동작은 겹쳐 받지 않습니다(잠금도).
    with pytest.raises(ControlError, match=r"이미 받아들인 전원 동작\(shutdown\)") as raised:
        await power.run(_ask(PowerAction.RESTART))
    with pytest.raises(ControlError, match="이미 받아들인 전원 동작"):
        await power.run(_ask(PowerAction.LOCK))
    assert raised.value.code is ControlErrorCode.FAILED

    gate.open()
    await power.settle()

    assert system.performed == [PowerAction.SHUTDOWN]


async def test_after_waking_another_action_can_be_taken(
    power: PowerControl, system: FakePower, gate: _Gate
) -> None:
    # 절전에서 깨어난 뒤에는 다시 전원 동작을 받을 수 있어야 합니다.
    gate.open()
    await power.run(_ask(PowerAction.SLEEP))
    await power.settle()

    await power.run(_ask(PowerAction.HIBERNATE))
    await power.settle()

    assert system.performed == [PowerAction.SLEEP, PowerAction.HIBERNATE]


async def test_lock_failure_is_reported_with_its_reason(
    power: PowerControl, system: FakePower
) -> None:
    system.failure = PermissionError(5, "액세스가 거부되었습니다")

    with pytest.raises(ControlError, match="액세스가 거부되었습니다") as raised:
        await power.run(_ask(PowerAction.LOCK))

    assert raised.value.code is ControlErrorCode.FAILED


async def test_failure_after_the_grace_is_logged_and_frees_the_slot(
    power: PowerControl, system: FakePower, gate: _Gate, caplog: pytest.LogCaptureFixture
) -> None:
    system.failure = OSError(1, "shutdown 명령이 실패했습니다")
    gate.open()

    with caplog.at_level(logging.ERROR, logger="agent.control.power_control"):
        await power.run(_ask(PowerAction.SHUTDOWN))
        await power.settle()

    # 답은 이미 나갔으므로 알릴 곳이 없습니다. 로그에 남기고, 다음 동작을 받을 수 있게 합니다.
    assert "shutdown 명령이 실패했습니다" in caplog.text
    system.failure = None
    await power.run(_ask(PowerAction.LOCK))
    assert system.performed == [PowerAction.LOCK]
