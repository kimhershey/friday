"""
@file system_settings.py
@description PC 제어와 조회(HST-CTL-04) — 음량, 화면 밝기, Wi-Fi, 블루투스를 읽고 바꿉니다(PC-03).
@module agent.control.system_settings

운영체제를 다루는 일은 `SettingsController`에 맡기고, 여기서는 값을 셈하고 결과를 확인합니다.
- 더하거나 빼는 값은 지금 값에서 셈해 0~100 안으로 맞춥니다.
- 바꾼 뒤에는 다시 읽어, 실제로 된 값을 돌려줍니다.
- 이 PC에서 할 수 없는 설정(장치가 없거나 지원하지 않음)은 한 척하지 않고 못 한다고 알립니다.
"""

import asyncio
from collections.abc import Callable
from functools import partial

from agent.control.ports import ControlError, RadioKind, SettingsController
from shared.protocol.host_control import (
    SETTING_LEVEL_MAX,
    ControlErrorCode,
    NoArguments,
    SystemSetting,
    SystemSettingArguments,
    SystemSettingChangeData,
    SystemSettingsData,
)

_FAILED = "설정을 다루지 못했습니다: {reason}"
_NO_VOLUME = "이 PC에서 소리를 내는 장치를 찾지 못해 음량을 바꿀 수 없습니다."
_NO_BRIGHTNESS = (
    "이 PC의 모니터는 프로그램으로 밝기를 바꿀 수 없습니다. 모니터의 단추로 바꿔야 합니다."
)
_NO_RADIO = {
    RadioKind.WIFI: "이 PC에서 Wi-Fi 장치를 찾지 못했습니다.",
    RadioKind.BLUETOOTH: "이 PC에서 블루투스 장치를 찾지 못했습니다.",
}
_RADIO_KINDS = {
    SystemSetting.WIFI: RadioKind.WIFI,
    SystemSetting.BLUETOOTH: RadioKind.BLUETOOTH,
}


def _unsupported(detail: str) -> ControlError:
    return ControlError(ControlErrorCode.UNSUPPORTED, detail)


def _new_level(current: int, arguments: SystemSettingArguments) -> int:
    """정할 값을 셈합니다. 더하거나 빼는 값이면 지금 값에서 셈해 0~100 안으로 맞춥니다."""
    if arguments.level is not None:
        return arguments.level
    wanted = current + (arguments.change or 0)
    return min(max(wanted, 0), SETTING_LEVEL_MAX)


class SystemSettings:
    """시스템 설정을 읽고 바꾸는 일을 맡습니다."""

    def __init__(self, controller: SettingsController) -> None:
        """
        @param controller: 설정을 운영체제에서 읽고 바꾸는 구현
        """
        self._controller = controller

    async def _call[ResultT](self, work: Callable[[], ResultT]) -> ResultT:
        """운영체제를 다루는 일을 다른 스레드에서 하고, 오류를 사람이 읽는 까닭으로 옮깁니다."""
        try:
            return await asyncio.to_thread(work)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            raise ControlError(ControlErrorCode.FAILED, _FAILED.format(reason=reason)) from error

    async def _read[ResultT](self, work: Callable[[], ResultT | None]) -> ResultT | None:
        """상태를 읽습니다. 읽다가 실패한 것은 알 수 없는 것으로 봅니다(다른 설정은 마저 읽음)."""
        try:
            return await asyncio.to_thread(work)
        except OSError:
            return None

    async def get(self, _arguments: NoArguments) -> SystemSettingsData:
        """음량, 밝기, Wi-Fi, 블루투스의 지금 상태를 읽습니다."""
        volume = await self._read(self._controller.volume)
        return SystemSettingsData(
            volume=None if volume is None else volume[0],
            is_muted=None if volume is None else volume[1],
            brightness=await self._read(self._controller.brightness),
            wifi_on=await self._read(partial(self._controller.radio, RadioKind.WIFI)),
            bluetooth_on=await self._read(partial(self._controller.radio, RadioKind.BLUETOOTH)),
        )

    # ── 바꾸기 ────────────────────────────────────────────────

    async def _volume(self) -> tuple[int, bool]:
        volume = await self._call(self._controller.volume)
        if volume is None:
            raise _unsupported(_NO_VOLUME)
        return volume

    async def _change_volume(self, arguments: SystemSettingArguments) -> SystemSettingChangeData:
        previous, was_muted = await self._volume()
        level = _new_level(previous, arguments)
        await self._call(partial(self._controller.set_volume, level))
        # 소리를 키웠는데 음소거라 들리지 않는 일이 없게, 값을 올렸으면 음소거를 풉니다.
        unmuted = was_muted and level > 0 and level >= previous
        if unmuted:
            await self._call(partial(self._controller.set_muted, False))
        now, _ = await self._volume()
        return SystemSettingChangeData(
            setting=SystemSetting.VOLUME, level=now, previous_level=previous, unmuted=unmuted
        )

    async def _change_mute(self, muted: bool) -> SystemSettingChangeData:
        _, was_muted = await self._volume()
        await self._call(partial(self._controller.set_muted, muted))
        _, is_muted = await self._volume()
        return SystemSettingChangeData(
            setting=SystemSetting.MUTE, on=is_muted, previous_on=was_muted
        )

    async def _brightness(self) -> int:
        brightness = await self._call(self._controller.brightness)
        if brightness is None:
            raise _unsupported(_NO_BRIGHTNESS)
        return brightness

    async def _change_brightness(
        self, arguments: SystemSettingArguments
    ) -> SystemSettingChangeData:
        previous = await self._brightness()
        level = _new_level(previous, arguments)
        await self._call(partial(self._controller.set_brightness, level))
        return SystemSettingChangeData(
            setting=SystemSetting.BRIGHTNESS,
            level=await self._brightness(),
            previous_level=previous,
        )

    async def _radio(self, kind: RadioKind) -> bool:
        is_on = await self._call(partial(self._controller.radio, kind))
        if is_on is None:
            raise _unsupported(_NO_RADIO[kind])
        return is_on

    async def _change_radio(self, setting: SystemSetting, on: bool) -> SystemSettingChangeData:
        kind = _RADIO_KINDS[setting]
        was_on = await self._radio(kind)
        # 이미 그 상태면 건드리지 않습니다.
        if was_on != on:
            await self._call(partial(self._controller.set_radio, kind, on))
        return SystemSettingChangeData(
            setting=setting, on=await self._radio(kind), previous_on=was_on
        )

    async def change(self, arguments: SystemSettingArguments) -> SystemSettingChangeData:
        """
        설정 하나를 바꾸고, 바꾼 뒤에 다시 읽은 값을 돌려줍니다.

        @raises ControlError: 이 PC에서 할 수 없는 설정이거나 바꾸다 실패했을 때
        """
        setting = arguments.setting
        if setting is SystemSetting.VOLUME:
            return await self._change_volume(arguments)
        if setting is SystemSetting.BRIGHTNESS:
            return await self._change_brightness(arguments)
        # 켜고 끄는 설정은 규약이 `on`이 있는지 이미 확인했습니다.
        is_on = bool(arguments.on)
        if setting is SystemSetting.MUTE:
            return await self._change_mute(is_on)
        return await self._change_radio(setting, is_on)
