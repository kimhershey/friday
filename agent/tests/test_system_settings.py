"""
@file test_system_settings.py
@description 시스템 설정(HST-CTL-04)이 값을 바르게 셈하고, 바꾼 뒤의 값을 돌려주고, 못 하는 것을 못 한다고 알리는지 확인합니다(PC-03).
@module agent.tests.test_system_settings

운영체제 노릇은 가짜 구현이 합니다. 실제 음량이나 무선 장치는 건드리지 않습니다.
"""

import pytest
from pydantic import ValidationError

from agent.control.ports import ControlError, RadioKind
from agent.control.system_settings import SystemSettings
from agent.tests.settings_fakes import FakeSettings
from shared.protocol.host_control import (
    ControlErrorCode,
    NoArguments,
    SystemSetting,
    SystemSettingArguments,
)


@pytest.fixture
def system() -> FakeSettings:
    return FakeSettings()


@pytest.fixture
def settings(system: FakeSettings) -> SystemSettings:
    return SystemSettings(system)


def _change(setting: SystemSetting, **values: int | bool) -> SystemSettingArguments:
    return SystemSettingArguments(setting=setting, **values)


# ── 읽기 ─────────────────────────────────────────────────────


async def test_current_settings_are_read_together(settings: SystemSettings) -> None:
    state = await settings.get(NoArguments())

    assert state.model_dump() == {
        "volume": 40,
        "is_muted": False,
        "brightness": 70,
        "wifi_on": True,
        "bluetooth_on": False,
    }


async def test_what_this_pc_lacks_is_reported_as_unknown(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.level = None
    system.light = None
    del system.radios[RadioKind.BLUETOOTH]

    state = await settings.get(NoArguments())

    assert (state.volume, state.is_muted, state.brightness) == (None, None, None)
    assert (state.wifi_on, state.bluetooth_on) == (True, None)


async def test_one_failed_reading_does_not_hide_the_others(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.failure = OSError("무선 장치를 읽지 못함")

    state = await settings.get(NoArguments())

    assert (state.volume, state.brightness) == (40, 70)
    assert (state.wifi_on, state.bluetooth_on) == (None, None)


# ── 음량 ─────────────────────────────────────────────────────


async def test_volume_is_set_to_a_level(settings: SystemSettings, system: FakeSettings) -> None:
    result = await settings.change(_change(SystemSetting.VOLUME, level=25))

    assert (result.level, result.previous_level, result.unmuted) == (25, 40, False)
    assert system.level == 25


@pytest.mark.parametrize(("change", "expected"), [(10, 50), (-15, 25), (90, 100), (-70, 0)])
async def test_volume_change_is_counted_from_now_and_kept_in_range(
    settings: SystemSettings, change: int, expected: int
) -> None:
    result = await settings.change(_change(SystemSetting.VOLUME, change=change))

    assert (result.level, result.previous_level) == (expected, 40)


async def test_raising_the_volume_unmutes_but_lowering_does_not(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.muted = True

    lowered = await settings.change(_change(SystemSetting.VOLUME, change=-10))
    still_muted = system.muted
    raised = await settings.change(_change(SystemSetting.VOLUME, change=20))

    assert (lowered.unmuted, still_muted) == (False, True)
    assert (raised.unmuted, system.muted) == (True, False)


async def test_mute_is_switched_and_the_earlier_state_reported(
    settings: SystemSettings, system: FakeSettings
) -> None:
    muted = await settings.change(_change(SystemSetting.MUTE, on=True))
    unmuted = await settings.change(_change(SystemSetting.MUTE, on=False))

    assert (muted.on, muted.previous_on) == (True, False)
    assert (unmuted.on, unmuted.previous_on) == (False, True)
    assert system.level == 40


async def test_volume_without_an_output_device_is_refused(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.level = None

    with pytest.raises(ControlError, match="소리를 내는 장치를 찾지 못해") as raised:
        await settings.change(_change(SystemSetting.VOLUME, level=30))

    assert raised.value.code is ControlErrorCode.UNSUPPORTED


async def test_failure_while_changing_is_reported_with_its_reason(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.failure = PermissionError(5, "액세스가 거부되었습니다")

    with pytest.raises(ControlError, match="액세스가 거부되었습니다") as raised:
        await settings.change(_change(SystemSetting.VOLUME, level=30))

    assert raised.value.code is ControlErrorCode.FAILED


# ── 밝기 ─────────────────────────────────────────────────────


async def test_brightness_reports_what_the_monitor_really_took(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.light_step = 10

    result = await settings.change(_change(SystemSetting.BRIGHTNESS, change=-25))

    # 45를 시켰지만 모니터는 40으로 맞췄습니다. 다시 읽은 값을 돌려줍니다.
    assert (result.level, result.previous_level) == (40, 70)


async def test_brightness_is_refused_when_the_monitor_cannot_do_it(
    settings: SystemSettings, system: FakeSettings
) -> None:
    system.light = None

    with pytest.raises(ControlError, match="모니터의 단추로 바꿔야 합니다") as raised:
        await settings.change(_change(SystemSetting.BRIGHTNESS, level=50))

    assert raised.value.code is ControlErrorCode.UNSUPPORTED


# ── 무선 장치 ────────────────────────────────────────────────


async def test_radio_is_switched_only_when_its_state_differs(
    settings: SystemSettings, system: FakeSettings
) -> None:
    already = await settings.change(_change(SystemSetting.WIFI, on=True))
    turned_on = await settings.change(_change(SystemSetting.BLUETOOTH, on=True))
    turned_off = await settings.change(_change(SystemSetting.WIFI, on=False))

    assert (already.on, already.previous_on) == (True, True)
    assert (turned_on.setting, turned_on.on, turned_on.previous_on) == (
        SystemSetting.BLUETOOTH,
        True,
        False,
    )
    assert (turned_off.on, turned_off.previous_on) == (False, True)
    assert system.radio_writes == [(RadioKind.BLUETOOTH, True), (RadioKind.WIFI, False)]


async def test_missing_radio_is_refused(settings: SystemSettings, system: FakeSettings) -> None:
    del system.radios[RadioKind.BLUETOOTH]

    with pytest.raises(ControlError, match="블루투스 장치를 찾지 못했습니다") as raised:
        await settings.change(_change(SystemSetting.BLUETOOTH, on=True))

    assert raised.value.code is ControlErrorCode.UNSUPPORTED
    assert system.radio_writes == []


# ── 인자의 모양 ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "values",
    [
        {"setting": "volume"},
        {"setting": "volume", "level": 30, "change": 5},
        {"setting": "volume", "on": True, "level": 30},
        {"setting": "brightness", "on": False},
        {"setting": "wifi"},
        {"setting": "wifi", "on": True, "level": 10},
        {"setting": "mute", "change": 5},
        {"setting": "volume", "level": 101},
        {"setting": "brightness", "change": -101},
    ],
)
def test_arguments_that_do_not_fit_the_setting_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SystemSettingArguments.model_validate(values)
