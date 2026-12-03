"""
@file quiet_hours.py
@description schema — 설정 창의 조용한 시간 탭이 바꾸는 값(쓸지, 시작과 끝, 그 시간에 울리는 것)의 요청과 응답 모양입니다.
@module backend.app.schemas.quiet_hours

시각은 사용자가 있는 곳의 시각(시간대 없음)으로 주고받습니다. 끝이 시작보다 이르면 자정을 넘기는 시간입니다.
"""

from datetime import time
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator


class QuietRings(StrEnum):
    """조용한 시간에 소리 내어 알리는 것. 알람은 언제나 울립니다(시안 WSettings)."""

    ALARMS = "alarms"
    ALARMS_AND_REMINDERS = "alarms_and_reminders"


# 저장된 값이 없을 때의 값. 쓰기는 꺼 둡니다. 맞춰 둔 알림이 말없이 지나가지 않게 하기 위해서입니다.
DEFAULT_IS_ENABLED = False
DEFAULT_START = time(23, 0)
DEFAULT_END = time(7, 0)
DEFAULT_RINGS = QuietRings.ALARMS


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def _to_minute(value: time) -> time:
    """시각을 분까지만 남깁니다. 시간대가 붙은 시각은 받지 않습니다."""
    if value.tzinfo is not None:
        raise ValueError("시각에는 시간대를 붙이지 않습니다.")
    return value.replace(second=0, microsecond=0)


class QuietHoursView(_Schema):
    """
    조용한 시간의 설정.

    @param is_enabled: 조용한 시간을 쓸지
    @param start: 시작하는 시각
    @param end: 끝나는 시각
    @param rings: 그 시간에 소리 내어 알리는 것
    @param is_quiet_now: 지금이 조용한 시간인지
    """

    is_enabled: bool
    start: time
    end: time
    rings: QuietRings
    is_quiet_now: bool


class QuietHoursBody(_Schema):
    """조용한 시간을 바꾸는 요청. 적은 항목만 바꿉니다."""

    is_enabled: bool | None = None
    start: time | None = None
    end: time | None = None
    rings: QuietRings | None = None

    @field_validator("start", "end")
    @classmethod
    def _minute_only(cls, value: time | None) -> time | None:
        return None if value is None else _to_minute(value)
