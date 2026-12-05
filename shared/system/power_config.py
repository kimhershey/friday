"""
@file power_config.py
@description 공용 기반 — Windows 전원 설정의 "절전 모드 해제 타이머 허용"을 읽고 바꾸는 어댑터입니다(DEP-INST-03).
@module shared.system.power_config

설치 단계와 호스트 에이전트(첫 설정 화면의 자동 시작 단계)가 함께 씁니다.

이 설정이 "사용"이 아니면, 잠든 PC를 예약 시각에 깨우지 못합니다(PW-03).
powercfg를 부르는 곳은 여기 하나입니다. powercfg의 출력은 Windows의 표시 언어를 따르므로,
글이 아니라 값(0x로 시작하는 숫자)의 자리로 읽습니다.
"""

import re
from dataclasses import dataclass

from shared.system.commands import CommandRunner

_PROGRAM = "powercfg"
_SCHEME = "SCHEME_CURRENT"
_GROUP = "SUB_SLEEP"
_SETTING = "RTCWAKE"
_ENABLED = 1
_DISABLED = 0
_CURRENT_VALUE = re.compile(r"0x([0-9a-fA-F]{8})\s*$", re.MULTILINE)


@dataclass(frozen=True)
class WakeTimerSetting:
    """
    깨우기 타이머 설정의 지금 값.

    @param on_ac: 전원에 꽂혀 있을 때의 값(0 사용 안 함, 1 사용, 2 중요한 타이머만)
    @param on_battery: 배터리로 돌 때의 값
    """

    on_ac: int
    on_battery: int

    @property
    def is_enabled(self) -> bool:
        """두 경우 모두 "사용"인지."""
        return self.on_ac == _ENABLED and self.on_battery == _ENABLED


def parse_wake_timer_setting(output: str) -> WakeTimerSetting | None:
    """
    `powercfg /query`의 출력에서 지금 값을 읽습니다.

    출력의 끝에는 전원에 꽂혀 있을 때의 값과 배터리로 돌 때의 값이 0x로 시작하는 숫자로 차례로 나옵니다.

    @param output: powercfg의 출력
    @returns: 지금 값. 읽지 못하면 None
    """
    values = _CURRENT_VALUE.findall(output)
    if len(values) < 2:
        return None
    on_ac, on_battery = (int(value, 16) for value in values[-2:])
    return WakeTimerSetting(on_ac=on_ac, on_battery=on_battery)


class WindowsPowerConfig:
    """
    powercfg로 전원 설정을 읽고 바꾸는 구현.

    @param runner: 바깥 프로그램을 부르는 실행기
    """

    def __init__(self, runner: CommandRunner) -> None:
        self._runner = runner

    async def read_wake_timers(self) -> WakeTimerSetting | None:
        """
        지금 전원 관리 옵션의 깨우기 타이머 설정을 읽습니다.

        @returns: 지금 값. 읽지 못하면 None
        """
        result = await self._runner.run([_PROGRAM, "/query", _SCHEME, _GROUP, _SETTING])
        if not result.succeeded:
            return None
        return parse_wake_timer_setting(result.output)

    async def enable_wake_timers(self) -> str | None:
        """
        깨우기 타이머를 전원에 꽂혀 있을 때와 배터리로 돌 때 모두 "사용"으로 바꿉니다.

        @returns: 실패한 까닭. 성공이면 None
        """
        return await self._set_wake_timers(_ENABLED)

    async def disable_wake_timers(self) -> str | None:
        """
        깨우기 타이머를 전원에 꽂혀 있을 때와 배터리로 돌 때 모두 "사용 안 함"으로 바꿉니다.

        @returns: 실패한 까닭. 성공이면 None
        """
        return await self._set_wake_timers(_DISABLED)

    async def _set_wake_timers(self, value: int) -> str | None:
        commands = (
            [_PROGRAM, "/setacvalueindex", _SCHEME, _GROUP, _SETTING, str(value)],
            [_PROGRAM, "/setdcvalueindex", _SCHEME, _GROUP, _SETTING, str(value)],
            # 바꾼 값은 전원 관리 옵션을 다시 골라야 적용됩니다.
            [_PROGRAM, "/setactive", _SCHEME],
        )
        for command in commands:
            result = await self._runner.run(command)
            if not result.succeeded:
                return result.tail() or "powercfg가 실패했습니다."
        return None
