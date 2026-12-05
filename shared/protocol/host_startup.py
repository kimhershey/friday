"""
@file host_startup.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 자동 시작과 깨우기 타이머의 상태를 묻고 바꾸게 하는 메시지입니다(IF-03, PW-03, PW-05).
@module shared.protocol.host_startup

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
Windows의 자동 로그인은 프라이데이가 바꾸지 않고 켜져 있는지만 알립니다.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

# 명령 이름.
COMMAND_STARTUP_STATUS = "startup.status"
COMMAND_STARTUP_SET = "startup.set"


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SwitchState(StrEnum):
    """켜고 끄는 설정 하나의 지금 상태."""

    ON = "on"
    OFF = "off"
    # 읽지 못함(권한이 없거나 그 설정이 없는 PC).
    UNKNOWN = "unknown"


class StartupStatusData(_Message):
    """
    자동 시작에 얽힌 Windows 설정의 지금 상태.

    @param autostart: 로그온하면 이 설치의 프라이데이를 시작하는 작업이 등록돼 있는지
    @param wake_timers: 전원 설정의 "절전 모드 해제 타이머 허용"이 "사용"인지
    @param auto_login: Windows의 자동 로그인이 켜져 있는지
    """

    autostart: SwitchState
    wake_timers: SwitchState
    auto_login: SwitchState


class StartupSetArguments(_Message):
    """
    바꿀 설정. 적지 않은 것은 그대로 둡니다.

    @param autostart: 로그온 작업을 등록할지(True) 지울지(False)
    @param wake_timers: 깨우기 타이머를 "사용"으로 둘지(True) "사용 안 함"으로 둘지(False)
    """

    autostart: bool | None = None
    wake_timers: bool | None = None
