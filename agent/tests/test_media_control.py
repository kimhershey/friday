"""
@file test_media_control.py
@description 미디어 명령(HST-CTL-02)이 미디어 키로 옮겨지고, 실패를 까닭과 함께 알리는지 확인합니다(PC-08).
@module agent.tests.test_media_control
"""

import pytest

from agent.control.media_control import MediaControl
from agent.control.ports import ControlError
from shared.protocol.host_control import ControlErrorCode, MediaAction, MediaControlArguments


class _FakeKeys:
    """누른 미디어 키를 적어 두는 가짜 구현."""

    def __init__(self) -> None:
        self.pressed: list[MediaAction] = []
        self.failure: OSError | None = None

    def press(self, action: MediaAction) -> None:
        if self.failure is not None:
            raise self.failure
        self.pressed.append(action)


@pytest.mark.parametrize("action", list(MediaAction))
async def test_each_action_presses_its_media_key_once(action: MediaAction) -> None:
    keys = _FakeKeys()

    result = await MediaControl(keys).control(MediaControlArguments(action=action))

    assert keys.pressed == [action]
    assert result.action is action


async def test_failure_is_reported_with_its_reason() -> None:
    keys = _FakeKeys()
    keys.failure = PermissionError(5, "액세스가 거부되었습니다")

    with pytest.raises(ControlError, match="액세스가 거부되었습니다") as raised:
        await MediaControl(keys).control(MediaControlArguments(action=MediaAction.NEXT))

    assert raised.value.code is ControlErrorCode.FAILED
