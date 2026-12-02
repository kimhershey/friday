"""
@file media_control.py
@description PC 제어와 조회(HST-CTL-02) — 재생 중인 미디어에 재생·일시정지, 다음, 이전, 정지를 시킵니다(PC-08).
@module agent.control.media_control

키보드의 미디어 키를 누른 것과 같습니다. 재생 중인 것이 있었는지는 알 수 없습니다.
"""

import asyncio
from functools import partial

from agent.control.ports import ControlError, MediaController
from shared.protocol.host_control import ControlErrorCode, MediaControlArguments, MediaControlData

_FAILED = "미디어 키를 누르지 못했습니다: {reason}"


class MediaControl:
    """미디어 명령을 받아 운영체제의 미디어 키로 옮깁니다."""

    def __init__(self, controller: MediaController) -> None:
        """
        @param controller: 미디어 키를 누르는 구현
        """
        self._controller = controller

    async def control(self, arguments: MediaControlArguments) -> MediaControlData:
        """
        미디어 키를 한 번 누릅니다.

        @raises ControlError: 운영체제가 키를 누르게 두지 않았을 때
        """
        try:
            await asyncio.to_thread(partial(self._controller.press, arguments.action))
        except OSError as error:
            reason = error.strerror or type(error).__name__
            raise ControlError(ControlErrorCode.FAILED, _FAILED.format(reason=reason)) from error
        return MediaControlData(action=arguments.action)
