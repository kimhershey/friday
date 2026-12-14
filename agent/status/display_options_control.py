"""
@file display_options_control.py
@description 표시 창 관리(HST-STAT-04~06) — 백엔드가 시킨 대로 표시 창의 설정(전체 화면 프로그램 위, 화면 캡처, 마크를 띄울 모니터)을 알리고 바꿉니다(UI-12).
@module agent.status.display_options_control

설정 창에서 바꾼 값을 호스트 에이전트를 다시 띄우지 않고 입힙니다. 처음 값은 환경변수(FRIDAY_AGENT_DISPLAY_*)의 것입니다.
"""

import logging

from agent.status.display_director import DisplayDirector
from shared.protocol.host_control import NoArguments
from shared.protocol.host_display import (
    DisplayOptionsData,
    DisplayOptionsSetArguments,
    MonitorSize,
)

logger = logging.getLogger(__name__)


class DisplayOptionsControl:
    """표시 창의 설정을 알리고 바꾸는 명령의 처리기."""

    def __init__(self, director: DisplayDirector) -> None:
        """
        @param director: 떠 있어야 할 창을 정하는 쪽
        """
        self._director = director

    async def status(self, _arguments: NoArguments) -> DisplayOptionsData:
        """지금의 표시 창 설정을 알립니다."""
        return self._read()

    async def change(self, arguments: DisplayOptionsSetArguments) -> DisplayOptionsData:
        """
        적은 항목을 바꾸고, 바꾼 뒤의 상태를 알립니다. 창은 다음에 상태를 살필 때(0.2초쯤 안에) 맞춰집니다.

        @param arguments: 바꿀 항목. 적지 않은 것은 그대로 둡니다.
        """
        # 1) 전체 화면 프로그램 위에 띄울지.
        if arguments.over_fullscreen is not None:
            self._director.set_over_fullscreen(arguments.over_fullscreen)

        # 2) 화면 캡처에 넣을지. 창을 띄우는 쪽은 "뺄지"로 받습니다.
        if arguments.capture_included is not None:
            self._director.set_capture_excluded(not arguments.capture_included)

        # 3) 마크를 띄울 모니터.
        if arguments.mark_monitor is not None:
            self._director.set_mark_monitor(arguments.mark_monitor)

        # 4) 판과 기능 창을 늘 다른 창 위에 둘지.
        if arguments.panels_on_top is not None:
            self._director.set_panels_on_top(arguments.panels_on_top)

        data = self._read()
        logger.info(
            "표시 창의 설정을 바꿨습니다 "
            "(over_fullscreen=%s, capture_included=%s, mark_monitor=%s, panels_on_top=%s)",
            data.over_fullscreen,
            data.capture_included,
            data.mark_monitor.value,
            data.panels_on_top,
        )
        return data

    def _read(self) -> DisplayOptionsData:
        director = self._director
        return DisplayOptionsData(
            over_fullscreen=director.over_fullscreen,
            capture_included=not director.is_capture_excluded,
            mark_monitor=director.mark_monitor,
            panels_on_top=director.are_panels_on_top,
            # 설정 창이 모니터를 번호와 크기로 고르게 합니다(UX-03).
            monitors=tuple(
                MonitorSize(width=monitor.width, height=monitor.height)
                for monitor in director.monitors
            ),
        )
