"""
@file ports.py
@description 작업 실행기(SCH-TIME) — 예약 발동이 바깥에 시키는 일의 약속입니다.
@module scheduler.timing.ports
"""

from collections.abc import Sequence
from typing import Protocol

from shared.protocol.alarm_link import RingingAlarm


class AlarmBell(Protocol):
    """알람을 울리는 곳(호스트 에이전트). 구현은 연결 어댑터가 맡습니다."""

    async def show(self, alarms: Sequence[RingingAlarm]) -> None:
        """
        지금 울려야 하는 알람의 전체 목록을 알립니다. 비어 있으면 울리기를 그칩니다.

        붙어 있는 곳이 없어도 오류를 내지 않습니다. 나중에 붙으면 마지막 목록을 받습니다.

        @param alarms: 울리고 있는 알람(먼저 울리기 시작한 것부터)
        """
        ...
