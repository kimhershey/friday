"""
@file windows_settings_controller.py
@description PC 제어와 조회(HST-CTL-04) — Windows에서 음량, 화면 밝기, Wi-Fi, 블루투스를 읽고 바꿉니다(PC-03).
@module agent.control.windows_settings_controller

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_settings_controller`가 None을 내줌).
- 음량: 기본 출력 장치의 음량(Core Audio, pycaw).
- 밝기: 모니터에 직접 묻고(DDC/CI), 답하지 않으면 노트북의 화면에 묻습니다(WMI).
- Wi-Fi와 블루투스: 설정 앱과 같은 길(Windows 런타임의 무선 장치 API)로 켜고 끕니다. 관리자 권한이 필요 없습니다.
"""

import json
import sys

from agent.control.ports import RadioKind, SettingsController
from agent.control.windows_powershell import run_powershell

_PERCENT = 100
_POWERSHELL_SECONDS = 20.0

# Windows 런타임의 비동기 호출을 기다리는 준비 구문과 무선 장치 목록.
_RADIO_PREAMBLE = (
    "$ErrorActionPreference = 'Stop'; "
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
    "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
    "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
    "function Await($operation, $resultType) { "
    "$task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation)); "
    "$task.Wait(-1) | Out-Null; $task.Result }; "
    "[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null; "
    "[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime]"
    " | Out-Null; "
    "$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) "
    "([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]); "
)
_RADIO_LIST_SCRIPT = _RADIO_PREAMBLE + (
    "$found = @($radios | ForEach-Object { "
    "[pscustomobject]@{ Kind = $_.Kind.ToString(); State = $_.State.ToString() } }); "
    "ConvertTo-Json -InputObject $found -Compress"
)
# 켜고 끄는 구문의 뒷부분(틀). 종료 코드 3은 Windows가 허락하지 않음, 4는 그런 장치가 없음.
# 준비 구문에는 중괄호가 있어, 값을 끼우는 일은 이 뒷부분에만 합니다.
_RADIO_SET_TAIL = (
    "$access = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) "
    "([Windows.Devices.Radios.RadioAccessStatus]); "
    "if ($access.ToString() -ne 'Allowed') {{ exit 3 }}; "
    "$targets = @($radios | Where-Object {{ $_.Kind.ToString() -eq '{kind}' }}); "
    "if ($targets.Count -eq 0) {{ exit 4 }}; "
    "foreach ($radio in $targets) {{ "
    "$result = Await ($radio.SetStateAsync('{state}')) "
    "([Windows.Devices.Radios.RadioAccessStatus]); "
    "if ($result.ToString() -ne 'Allowed') {{ exit 3 }} }}"
)
# Windows 런타임이 쓰는 무선 장치의 이름과 상태의 이름.
_RADIO_NAMES = {RadioKind.WIFI: "WiFi", RadioKind.BLUETOOTH: "Bluetooth"}
_STATE_ON, _STATE_OFF = "On", "Off"

_WMI_BRIGHTNESS_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | "
    "Select-Object -First 1).CurrentBrightness"
)
_WMI_SET_BRIGHTNESS_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "$methods = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
    "Select-Object -First 1; "
    "Invoke-CimMethod -InputObject $methods -MethodName WmiSetBrightness "
    "-Arguments @{{ Timeout = [uint32]1; Brightness = [byte]{level} }} | Out-Null"
)


def radio_set_script(kind: RadioKind, on: bool) -> str:
    """
    무선 장치를 켜거나 끄는 PowerShell 구문을 만듭니다. 코드에 적어 둔 이름만 끼웁니다.

    @param kind: 무선 장치의 종류
    @param on: 켤지 끌지
    """
    state = _STATE_ON if on else _STATE_OFF
    return _RADIO_PREAMBLE + _RADIO_SET_TAIL.format(kind=_RADIO_NAMES[kind], state=state)


def brightness_set_script(level: int) -> str:
    """
    노트북의 화면 밝기를 정하는 PowerShell 구문을 만듭니다.

    @param level: 정할 밝기. 0~100 밖의 값은 그 안으로 맞춥니다.
    """
    bounded = min(max(int(level), 0), _PERCENT)
    return _WMI_SET_BRIGHTNESS_SCRIPT.format(level=bounded)


def parse_radio_states(output: str) -> dict[RadioKind, bool]:
    """
    무선 장치 목록의 JSON 출력을 종류별 켜짐 여부로 바꿉니다.

    @param output: PowerShell이 낸 JSON(항목이 하나면 객체일 수 있음)
    @returns: 있는 장치만 담은 표. 같은 종류가 여럿이면 하나라도 켜져 있으면 켜진 것으로 봅니다.
        꺼 둘 수도 켤 수도 없는 상태(Disabled, Unknown)의 장치는 뺍니다.
    """
    text = output.strip().lstrip("﻿")
    if not text:
        return {}
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return {}
    entries = loaded if isinstance(loaded, list) else [loaded]
    kinds = {name: kind for kind, name in _RADIO_NAMES.items()}
    states: dict[RadioKind, bool] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        kind = kinds.get(str(entry.get("Kind")))
        state = entry.get("State")
        if kind is None or state not in (_STATE_ON, _STATE_OFF):
            continue
        states[kind] = states.get(kind, False) or state == _STATE_ON
    return states


def parse_level(output: str) -> int | None:
    """
    PowerShell이 낸 숫자 한 줄을 0~100의 값으로 읽습니다.

    @returns: 읽은 값. 숫자가 아니거나 범위 밖이면 None
    """
    text = output.strip()
    if not text.isdecimal():
        return None
    level = int(text)
    return level if 0 <= level <= _PERCENT else None


def to_percent(current: int, low: int, high: int) -> int:
    """
    모니터가 알려 준 밝기를 0~100으로 옮깁니다.

    @param current: 지금 값
    @param low: 모니터의 가장 어두운 값
    @param high: 모니터의 가장 밝은 값
    """
    if high <= low:
        return 0
    bounded = min(max(current, low), high)
    return round((bounded - low) * _PERCENT / (high - low))


def from_percent(level: int, low: int, high: int) -> int:
    """
    0~100의 밝기를 모니터가 쓰는 값으로 옮깁니다.

    @param level: 정할 밝기(0~100)
    @param low: 모니터의 가장 어두운 값
    @param high: 모니터의 가장 밝은 값
    """
    if high <= low:
        return low
    return low + round(min(max(level, 0), _PERCENT) * (high - low) / _PERCENT)


def build_settings_controller() -> SettingsController | None:
    """
    이 운영체제에서 시스템 설정을 다루는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(설정 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsSettingsController()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import threading
    from collections.abc import Callable
    from ctypes import wintypes

    import comtypes
    from pycaw.pycaw import AudioUtilities

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)
    _EnumMonitorsProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    class _PhysicalMonitor(ctypes.Structure):
        _fields_ = (
            ("handle", wintypes.HANDLE),
            ("description", wintypes.WCHAR * 128),
        )

    _user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        _EnumMonitorsProc,
        wintypes.LPARAM,
    ]
    _user32.EnumDisplayMonitors.restype = wintypes.BOOL
    _dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [
        wintypes.HMONITOR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR.restype = wintypes.BOOL
    _dxva2.GetPhysicalMonitorsFromHMONITOR.argtypes = [
        wintypes.HMONITOR,
        wintypes.DWORD,
        ctypes.POINTER(_PhysicalMonitor),
    ]
    _dxva2.GetPhysicalMonitorsFromHMONITOR.restype = wintypes.BOOL
    _dxva2.GetMonitorBrightness.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _dxva2.GetMonitorBrightness.restype = wintypes.BOOL
    _dxva2.SetMonitorBrightness.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _dxva2.SetMonitorBrightness.restype = wintypes.BOOL
    _dxva2.DestroyPhysicalMonitors.argtypes = [wintypes.DWORD, ctypes.POINTER(_PhysicalMonitor)]
    _dxva2.DestroyPhysicalMonitors.restype = wintypes.BOOL

    # 스레드마다 COM을 한 번 준비했는지 적어 둡니다(명령은 스레드 묶음에서 돕니다).
    _com_state = threading.local()

    def _ensure_com() -> None:
        if not getattr(_com_state, "is_ready", False):
            comtypes.CoInitialize()
            _com_state.is_ready = True

    def _each_physical_monitor(work: Callable[[int], None]) -> None:
        """밝기를 물을 수 있는 실제 모니터마다 일을 시킵니다. 다 쓰면 손잡이를 돌려줍니다."""
        monitors: list[int] = []

        def visit(monitor: int, _device: int, _rect: object, _extra: int) -> bool:
            monitors.append(monitor)
            return True

        _user32.EnumDisplayMonitors(None, None, _EnumMonitorsProc(visit), 0)
        for monitor in monitors:
            count = wintypes.DWORD(0)
            has_count = _dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(monitor, ctypes.byref(count))
            if not has_count or count.value == 0:
                continue
            physical = (_PhysicalMonitor * count.value)()
            if not _dxva2.GetPhysicalMonitorsFromHMONITOR(monitor, count.value, physical):
                continue
            try:
                for item in physical:
                    work(item.handle)
            finally:
                _dxva2.DestroyPhysicalMonitors(count.value, physical)

    def _monitor_range(handle: int) -> tuple[int, int, int] | None:
        """모니터에 밝기의 범위와 지금 값을 묻습니다. 답하지 않는 모니터면 None."""
        low, current, high = wintypes.DWORD(0), wintypes.DWORD(0), wintypes.DWORD(0)
        is_answered = _dxva2.GetMonitorBrightness(
            handle, ctypes.byref(low), ctypes.byref(current), ctypes.byref(high)
        )
        if not is_answered:
            return None
        return low.value, current.value, high.value

    class WindowsSettingsController:
        """Core Audio, 모니터의 DDC/CI와 WMI, Windows 런타임으로 시스템 설정을 다루는 구현."""

        # ── 음량 ──────────────────────────────────────────────

        def volume(self) -> tuple[int, bool] | None:
            """기본 출력 장치의 음량과 음소거 여부를 읽습니다. 장치가 없으면 None."""
            _ensure_com()
            try:
                endpoint = AudioUtilities.GetSpeakers().EndpointVolume
                level = round(float(endpoint.GetMasterVolumeLevelScalar()) * _PERCENT)
                return min(max(level, 0), _PERCENT), bool(endpoint.GetMute())
            except comtypes.COMError:
                return None

        def set_volume(self, level: int) -> None:
            """기본 출력 장치의 음량을 정합니다."""
            _ensure_com()
            try:
                endpoint = AudioUtilities.GetSpeakers().EndpointVolume
                endpoint.SetMasterVolumeLevelScalar(level / _PERCENT, None)
            except comtypes.COMError as error:
                raise OSError("음량을 바꾸지 못했습니다.") from error

        def set_muted(self, muted: bool) -> None:
            """기본 출력 장치를 음소거하거나 풉니다."""
            _ensure_com()
            try:
                AudioUtilities.GetSpeakers().EndpointVolume.SetMute(int(muted), None)
            except comtypes.COMError as error:
                raise OSError("음소거를 바꾸지 못했습니다.") from error

        # ── 밝기 ──────────────────────────────────────────────

        def brightness(self) -> int | None:
            """화면 밝기를 읽습니다. 모니터에 먼저 묻고, 답이 없으면 노트북의 화면에 묻습니다."""
            levels: list[int] = []

            def read(handle: int) -> None:
                answer = _monitor_range(handle)
                if answer is not None:
                    low, current, high = answer
                    levels.append(to_percent(current, low, high))

            _each_physical_monitor(read)
            if levels:
                return levels[0]
            try:
                output = run_powershell(_WMI_BRIGHTNESS_SCRIPT, seconds=_POWERSHELL_SECONDS)
            except OSError:
                return None
            return parse_level(output)

        def set_brightness(self, level: int) -> None:
            """화면 밝기를 정합니다. 답하는 모니터가 여럿이면 모두 같은 밝기로 맞춥니다."""
            changed: list[bool] = []

            def write(handle: int) -> None:
                answer = _monitor_range(handle)
                if answer is None:
                    return
                low, _current, high = answer
                value = from_percent(level, low, high)
                changed.append(bool(_dxva2.SetMonitorBrightness(handle, value)))

            _each_physical_monitor(write)
            if any(changed):
                return
            run_powershell(brightness_set_script(level), seconds=_POWERSHELL_SECONDS)

        # ── 무선 장치 ─────────────────────────────────────────

        def radio(self, kind: RadioKind) -> bool | None:
            """무선 장치가 켜져 있는지 읽습니다. 장치가 없으면 None."""
            output = run_powershell(
                _RADIO_LIST_SCRIPT, seconds=_POWERSHELL_SECONDS, needs_windows_runtime=True
            )
            return parse_radio_states(output).get(kind)

        def set_radio(self, kind: RadioKind, on: bool) -> None:
            """무선 장치를 켜거나 끕니다."""
            script = radio_set_script(kind, on)
            run_powershell(script, seconds=_POWERSHELL_SECONDS, needs_windows_runtime=True)
