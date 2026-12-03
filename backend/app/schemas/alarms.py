"""
@file alarms.py
@description 알람과 알림(SVC-SCHD) — 지금 울리는 알람과 알림을 화면에 알리는 모양입니다.
@module backend.app.schemas.alarms

주 화면의 알림 판(HD-06)이 쓰는 값입니다. 종류는 부호로만 보내고, 화면에 보일 문구는 웹이 고릅니다.
이름은 사용자가 지은 글이라 그대로 보입니다.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

# 상태 스트림(IF-14)으로 보내는 사건의 이름. 울리는 알람과 알림의 목록이 바뀔 때마다 보냅니다.
EVENT_ALARMS = "alarms"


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
