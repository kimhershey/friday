"""
@file alarm_link.py
@description 내부 통신 규약(CMN-PROTO) — IF-08 작업 실행기 ↔ 호스트 에이전트 연결의 메시지입니다.
@module shared.protocol.alarm_link

작업 실행기는 지금 울려야 하는 알람의 전체 목록을 보냅니다. 목록이 비면 울리기를 그칩니다.
바뀐 것만 보내지 않고 전체를 보내므로, 연결이 끊겼다 붙어도 마지막 목록 하나로 상태가 맞습니다.
호스트 에이전트는 트레이의 "종료"를 고르면 프라이데이를 끝내 달라고 청합니다.
"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# 작업 실행기 → 호스트 에이전트: 지금 울려야 하는 알람의 전체 목록.
KIND_ALARM_RINGING = "alarm.ringing"

# 호스트 에이전트 → 작업 실행기: 프라이데이를 모두 끝내 달라는 청(트레이의 "종료", HST-STAT-01).
KIND_SCHEDULER_QUIT = "scheduler.quit"

# 한 번에 울릴 수 있는 알람의 최대 건수. 넘는 것은 다음 목록에서 보냅니다.
MAX_RINGING_ALARMS = 20


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RingingAlarm(_Message):
    """
    울리고 있는 알람 하나.

    @param run_id: 수행 기록의 번호
    @param title: 알람의 이름
    @param ringing_since: 울리기 시작한 시각. 소리를 점점 키울 때 기준으로 씁니다.
    """

    run_id: Annotated[str, Field(min_length=1, max_length=64)]
    title: Annotated[str, Field(max_length=100)]
    ringing_since: datetime


class AlarmRinging(_Message):
    """
    지금 울려야 하는 알람의 전체 목록. 비어 있으면 울리기를 그칩니다.

    @param alarms: 울리고 있는 알람(먼저 울리기 시작한 것부터)
    """

    alarms: Annotated[tuple[RingingAlarm, ...], Field(max_length=MAX_RINGING_ALARMS)] = ()


class SchedulerQuit(_Message):
    """
    프라이데이를 모두 끝내 달라는 청. 작업 실행기는 종료 신호를 받았을 때와 같은 순서로 내립니다.

    내용은 없습니다. 서비스 토큰으로 붙은 호스트 에이전트만 보낼 수 있습니다.
    """
