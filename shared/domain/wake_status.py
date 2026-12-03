"""
@file wake_status.py
@description 공용 낱말(CMN) — 작업 실행기가 건 깨우기 타이머의 상태를 백엔드에 알리는 모양입니다(SC-05, PW-02).
@module shared.domain.wake_status

깨우기 타이머는 작업 실행기(SCH-PWR)만 겁니다. 걸었는지, 걸지 못했는지를 settings 테이블의 한 줄에
적어 두고, 백엔드는 그 줄을 읽어 예약 창에 알립니다. PC가 깨우기 타이머를 지원하지 않는데도
알람이 PC를 깨울 것처럼 보이는 일을 막으려는 것입니다.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

# 깨우기 타이머의 상태를 적어 두는 설정 키(settings 테이블).
WAKE_STATUS_SETTING_KEY = "power.wake_timer"


class WakeTimerState(StrEnum):
    """
    깨우기 타이머의 상태.

    IDLE은 깨울 예약이 없어 걸지 않은 것, ARMED는 건 것입니다. UNSUPPORTED는 이 운영체제나 PC가
    깨우기 타이머를 지원하지 않는 것, FAILED는 걸다가 오류가 난 것입니다.
    """

    IDLE = "idle"
    ARMED = "armed"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


@dataclass(frozen=True)
class WakeStatus:
    """
    깨우기 타이머의 상태 한 번.

    @param state: 걸었는지, 걸지 못했는지
    @param wake_at: PC를 깨우려는 시각. 깨울 예약이 없으면 None
    @param updated_at: 이 상태를 적은 시각(시간대가 있는 값)
    """

    state: WakeTimerState
    wake_at: datetime | None
    updated_at: datetime

    def to_setting(self) -> dict[str, Any]:
        """settings 테이블에 적을 값으로 바꿉니다."""
        return {
            "state": self.state.value,
            "wake_at": self.wake_at.isoformat() if self.wake_at is not None else None,
            "updated_at": self.updated_at.isoformat(),
        }


def _aware_time(value: object) -> datetime | None:
    """시간대가 있는 시각의 글만 받아들입니다."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def parse_wake_status(value: object) -> WakeStatus | None:
    """
    settings 테이블에서 읽은 값을 풉니다.

    @param value: 저장된 값
    @returns: 상태. 없거나 모양이 다르면 None
    """
    if not isinstance(value, dict):
        return None
    try:
        state = WakeTimerState(str(value.get("state")))
    except ValueError:
        return None
    updated_at = _aware_time(value.get("updated_at"))
    if updated_at is None:
        return None
    return WakeStatus(state=state, wake_at=_aware_time(value.get("wake_at")), updated_at=updated_at)
