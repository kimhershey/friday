"""
@file alarms.py
@description 알람과 알림(SVC-SCHD) — 지금 울리는 알람과 알림, 예약을 수행한 결과를 화면에 알리는 모양입니다.
@module backend.app.schemas.alarms

주 화면의 알림 판(HD-06)이 쓰는 값입니다. 종류와 상태는 부호로만 보내고, 화면에 보일 문구는 웹이 고릅니다.
이름은 사용자가 지은 글이라 그대로 보입니다.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# 상태 스트림(IF-14)으로 보내는 사건의 이름. 울리는 알람과 알림의 목록이 바뀔 때마다 보냅니다.
EVENT_ALARMS = "alarms"
# 예약을 수행한 결과 가운데 아직 화면에서 닫지 않은 것의 목록이 바뀔 때마다 보냅니다.
EVENT_SCHEDULE_RESULTS = "schedule_results"
# 화면에서 미룰 수 있는 가장 긴 시간(분). 실제 한도는 서비스가 설정에 맞춰 다시 자릅니다.
_MAX_SNOOZE_BODY_MINUTES = 24 * 60


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class RingingView(_Schema):
    """
    울리고 있는 알람이나 알림 하나.

    @param id: 수행 기록의 번호
    @param kind: 알람인지 알림인지
    @param title: 이름
    @param expected_at: 돌아올 예정이던 시각
    @param ringing_since: 이번에 울리기 시작한 시각. 미뤘다 다시 울리면 그때입니다.
    """

    id: uuid.UUID
    kind: Literal["alarm", "reminder"]
    title: str
    expected_at: datetime
    ringing_since: datetime


class RingingList(_Schema):
    """
    지금 울리는 알람과 알림의 전체 목록. 비어 있으면 울리는 것이 없습니다.

    @param items: 먼저 울리기 시작한 것부터
    """

    items: tuple[RingingView, ...] = ()


class SnoozeBody(_Schema):
    """
    울리는 알람이나 알림을 조금 뒤로 미루는 요청.

    @param minutes: 미루는 시간(분). 비우면 기본값을 씁니다.
    """

    minutes: Annotated[int, Field(ge=1, le=_MAX_SNOOZE_BODY_MINUTES)] | None = None


class SnoozeView(_Schema):
    """
    미룬 결과.

    @param minutes: 실제로 미룬 시간(분). 한도를 넘게 청하면 한도까지만 미룹니다.
    """

    minutes: int


class ResultView(_Schema):
    """
    예약을 수행한 결과 하나.

    @param id: 수행 기록의 번호
    @param kind: 명령 예약인지 전원 예약인지
    @param title: 예약의 이름
    @param status: 끝난 모양
    @param summary: 결과의 글. 명령 예약이면 프라이데이의 답입니다.
    @param finished_at: 끝난 시각
    """

    id: uuid.UUID
    kind: Literal["command", "power"]
    title: str
    status: Literal["succeeded", "failed"]
    summary: str
    finished_at: datetime


class ResultList(_Schema):
    """
    화면에서 아직 닫지 않은 결과의 목록.

    @param items: 새로 끝난 것부터
    """

    items: tuple[ResultView, ...] = ()
