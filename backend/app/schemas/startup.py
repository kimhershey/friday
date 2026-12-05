"""
@file startup.py
@description schema — 첫 설정 화면의 "자동 시작" 단계(UI-18)가 읽고 바꾸는 자동 시작, 깨우기 타이머, 시작할 때의 모드의 모양입니다.
@module backend.app.schemas.startup
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from shared.domain.display import ScreenMode
from shared.protocol.host_startup import SwitchState


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class StartupAvailability(StrEnum):
    """Windows의 설정을 볼 수 있는지."""

    READY = "ready"  # 호스트 에이전트가 읽고 바꿀 수 있음
    HOST_OFFLINE = "host_offline"  # 호스트 에이전트가 붙어 있지 않음
    UNSUPPORTED = "unsupported"  # 호스트 에이전트의 운영체제가 Windows가 아님


class StartupView(_Schema):
    """
    자동 시작에 얽힌 설정의 지금 상태.

    @param availability: Windows의 설정을 볼 수 있는지. 볼 수 없으면 아래 셋은 모름입니다.
    @param autostart: 로그온하면 프라이데이를 시작하는 작업이 등록돼 있는지
    @param wake_timers: 전원 설정의 깨우기 타이머가 "사용"인지
    @param auto_login: Windows의 자동 로그인이 켜져 있는지(프라이데이는 바꾸지 않음)
    @param start_mode: 첫 설정을 마친 뒤, 프라이데이가 시작할 때의 화면 모드
    """

    availability: StartupAvailability
    autostart: SwitchState = SwitchState.UNKNOWN
    wake_timers: SwitchState = SwitchState.UNKNOWN
    auto_login: SwitchState = SwitchState.UNKNOWN
    start_mode: ScreenMode


class StartupBody(_Schema):
    """
    바꿀 설정. 적지 않은 것은 그대로 둡니다.

    @param autostart: 로그온 작업을 등록할지 지울지
    @param wake_timers: 깨우기 타이머를 "사용"으로 둘지 "사용 안 함"으로 둘지
    @param start_mode: 시작할 때의 화면 모드
    """

    autostart: bool | None = None
    wake_timers: bool | None = None
    start_mode: ScreenMode | None = None
