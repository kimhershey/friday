"""
@file settings_tools.py
@description 내장 도구(SVC-BLT-04) — 음량, 화면 밝기, Wi-Fi, 블루투스를 읽고 바꾸는 도구입니다(PC-03).
@module backend.app.tools.settings_tools

바꾼 뒤에는 호스트 에이전트가 다시 읽은 값을 그대로 알립니다. 이 PC에서 할 수 없는 설정은
호스트 에이전트가 못 한다고 답하고, 그 까닭을 그대로 전합니다.
"""

import re
from typing import Any

from pydantic import BaseModel, ValidationError

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_control import (
    COMMAND_SETTINGS_GET,
    COMMAND_SETTINGS_SET,
    LEVEL_SETTINGS,
    SETTING_LEVEL_MAX,
    NoArguments,
    SystemSetting,
    SystemSettingArguments,
    SystemSettingChangeData,
    SystemSettingsData,
)

# 호스트 에이전트에 주는 시간(초). 무선 장치는 PowerShell을 거쳐 조금 걸립니다.
_SECONDS = 45.0
_TIMEOUT_MARGIN_SECONDS = 10.0
_UNKNOWN = "알 수 없음(이 PC에서 읽을 수 없음)"
_HOST_FAILED = "{action} 못했습니다. {detail}"
_BAD_SHAPE = (
    "인자가 설정과 맞지 않습니다. volume과 brightness는 level(0~100)이나 change(더하거나 뺄 값) "
    "가운데 하나만 넣고, mute·wifi·bluetooth는 on(true 또는 false)만 넣습니다."
)
# 설정의 이름과, 조사를 붙인 꼴(을/를, 은/는).
_NAMES = {
    SystemSetting.VOLUME: "음량",
    SystemSetting.MUTE: "음소거",
    SystemSetting.BRIGHTNESS: "화면 밝기",
    SystemSetting.WIFI: "Wi-Fi",
    SystemSetting.BLUETOOTH: "블루투스",
}
_OBJECTS = {
    SystemSetting.VOLUME: "음량을",
    SystemSetting.MUTE: "음소거를",
    SystemSetting.BRIGHTNESS: "화면 밝기를",
    SystemSetting.WIFI: "Wi-Fi를",
    SystemSetting.BLUETOOTH: "블루투스를",
}
_TOPICS = {
    SystemSetting.VOLUME: "음량은",
    SystemSetting.MUTE: "음소거는",
    SystemSetting.BRIGHTNESS: "화면 밝기는",
    SystemSetting.WIFI: "Wi-Fi는",
    SystemSetting.BLUETOOTH: "블루투스는",
}


def _on_off(is_on: bool | None) -> str:
    if is_on is None:
        return _UNKNOWN
    return "켜짐" if is_on else "꺼짐"


def _percent(level: int | None) -> str:
    return _UNKNOWN if level is None else f"{level}%"


def _state_text(state: SystemSettingsData) -> str:
    """읽은 상태를 모델이 읽을 글로 옮깁니다."""
    volume = _percent(state.volume)
    if state.is_muted:
        volume += " (음소거)"
    lines = [
        "[시스템 설정]",
        f"음량: {volume}",
        f"화면 밝기: {_percent(state.brightness)}",
        f"Wi-Fi: {_on_off(state.wifi_on)}",
        f"블루투스: {_on_off(state.bluetooth_on)}",
    ]
    return "\n".join(lines)


def _wanted(arguments: SystemSettingArguments) -> str:
    """어떻게 바꾸려는지 짧게 적습니다(승인 판과 활동 기록의 대상 칸)."""
    name = _NAMES[arguments.setting]
    if arguments.level is not None:
        return f"{name} {arguments.level}%"
    if arguments.change is not None:
        return f"{name} {arguments.change:+d}"
    return f"{name} {'켜기' if arguments.on else '끄기'}"


def _level_text(result: SystemSettingChangeData) -> str:
    """음량이나 밝기를 바꾼 결과의 글."""
    after = _percent(result.level)
    if result.level == result.previous_level:
        text = f"{_TOPICS[result.setting]} 그대로 {after}입니다."
    else:
        before = _percent(result.previous_level)
        text = f"{_OBJECTS[result.setting]} {before}에서 {after}로 바꿨습니다."
    if result.unmuted:
        text += " 음소거도 풀었습니다."
    return text


def _switch_text(result: SystemSettingChangeData) -> str:
    """음소거나 무선 장치를 켜고 끈 결과의 글."""
    if result.on == result.previous_on:
        return f"{_TOPICS[result.setting]} 이미 {_on_off(result.on)} 상태입니다."
    done = "켰습니다" if result.on else "껐습니다"
    return f"{_OBJECTS[result.setting]} {done}."


def _changed_text(result: SystemSettingChangeData) -> str:
    """바꾼 결과를 모델이 읽을 글로 옮깁니다."""
    if result.setting in LEVEL_SETTINGS:
        return _level_text(result)
    return _switch_text(result)


# 범위를 넘는 값을 맞춰 넣었을 때 사용자가 말한 원래 값을 담는 인자. `normalize`와 `fit_to_request`가 채웁니다.
_ASKED_LEVEL_KEY = "asked_level"
_NUMBERS = re.compile(r"\d+")
# 범위를 넘는 값을 맞췄을 때 모델에 알리는 글. 사용자에게 그대로 말하게 합니다.
_LIMITED = (
    "사용자가 말한 {asked}은(는) 범위(0~100)를 벗어나 {edge}인 {level}으로 맞췄습니다. 사용자에게 "
    "'{edge}가 {level}이라 {level}으로 맞췄습니다'라고 꼭 알려 주세요."
)


class _SettingsTool(Tool):
    """시스템 설정 도구의 공통 부분."""

    def __init__(self, *, host: HostControlService, spec: ToolSpec) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param spec: 도구의 등록 항목
        """
        self._host = host
        self._spec = spec

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _ask[ResultT: BaseModel](
        self, command: str, arguments: BaseModel, result_model: type[ResultT], *, action: str
    ) -> ResultT:
        """
        호스트 에이전트에 명령을 시키고 결과를 받습니다.

        @param action: 실패했을 때 앞에 붙일 말
        @raises ToolError: 호스트 에이전트에 닿지 못했거나 하지 못했다고 답했을 때
        """
        try:
            return await self._host.run(command, arguments, result_model, timeout_seconds=_SECONDS)
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(action=action, detail=error.detail)) from error


class GetSystemSettingsTool(_SettingsTool):
    """음량, 화면 밝기, Wi-Fi, 블루투스의 지금 상태를 알려 주는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        spec = ToolSpec(
            name="get_system_settings",
            title="시스템 설정 조회",
            description=(
                "이 PC의 음량과 음소거, 화면 밝기, Wi-Fi와 블루투스가 켜져 있는지를 읽습니다. "
                "지금 값을 물을 때 씁니다. 짐작으로 답하지 말고 이 도구로 읽은 것만 말합니다."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            base_grade=PermissionGrade.READ,
            group=ToolGroup.SYSTEM_SETTINGS,
            location=ExecutionLocation.HOST_AGENT,
            unattended_allowed=True,
            timeout_seconds=_SECONDS + _TIMEOUT_MARGIN_SECONDS,
        )
        super().__init__(host=host, spec=spec)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 상태를 물어 글로 돌려줍니다."""
        state = await self._ask(
            COMMAND_SETTINGS_GET, NoArguments(), SystemSettingsData, action="시스템 설정을 읽지"
        )
        summary = f"음량 {_percent(state.volume)} · 밝기 {_percent(state.brightness)}"
        return ToolOutput(text=_state_text(state), summary=summary)


class ChangeSystemSettingTool(_SettingsTool):
    """음량, 화면 밝기, Wi-Fi, 블루투스를 바꾸는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        properties = {
            "setting": {
                "type": "string",
                "enum": [setting.value for setting in SystemSetting],
                "description": (
                    "바꿀 설정. volume은 음량, mute는 음소거, brightness는 화면 밝기, "
                    "wifi와 bluetooth는 무선 장치입니다."
                ),
            },
            "level": {
                "type": "integer",
                "description": "volume과 brightness를 정할 값(0~100). change와 함께 쓰지 않습니다.",
                "minimum": 0,
                "maximum": SETTING_LEVEL_MAX,
            },
            "change": {
                "type": "integer",
                "description": (
                    "volume과 brightness를 지금 값에서 더하거나 뺄 값. '조금 키워 줘'는 10, "
                    "'조금 줄여 줘'는 -10을 씁니다."
                ),
                "minimum": -SETTING_LEVEL_MAX,
                "maximum": SETTING_LEVEL_MAX,
            },
            "on": {
                "type": "boolean",
                "description": "mute, wifi, bluetooth를 켤지(true) 끌지(false).",
            },
            _ASKED_LEVEL_KEY: {
                "type": "integer",
                "description": "프라이데이가 채우는 값입니다. 적지 않습니다.",
            },
        }
        spec = ToolSpec(
            name="change_system_setting",
            title="시스템 설정 변경",
            description=(
                "이 PC의 음량, 음소거, 화면 밝기, Wi-Fi, 블루투스를 바꿉니다. 한 번에 설정 하나를 바꿉니다. "
                "바꾼 뒤의 실제 값을 돌려주므로, 그 값을 사용자에게 말합니다."
            ),
            parameters={
                "type": "object",
                "properties": properties,
                "required": ["setting"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.SYSTEM_SETTINGS,
            location=ExecutionLocation.HOST_AGENT,
            timeout_seconds=_SECONDS + _TIMEOUT_MARGIN_SECONDS,
        )
        super().__init__(host=host, spec=spec)

    def normalize(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """
        0~100을 벗어난 level은 그 안으로 맞추고, 사용자가 말한 값을 따로 적어 둡니다.

        "소리 150으로 해 줘"는 가장 크게 하라는 뜻이 분명하므로 100으로 맞추되(2026-12-22 사용자 결정),
        결과에서 맞췄다는 것을 알릴 수 있게 원래 값을 남깁니다.
        """
        level = arguments.get("level")
        # bool은 int의 한 갈래라 따로 거릅니다. 수가 아닌 값은 형식 검증이 돌려보냅니다.
        if not isinstance(level, int) or isinstance(level, bool):
            return arguments
        if 0 <= level <= SETTING_LEVEL_MAX:
            return arguments
        bounded = min(max(level, 0), SETTING_LEVEL_MAX)
        return {**arguments, "level": bounded, _ASKED_LEVEL_KEY: level}

    def fit_to_request(self, arguments: dict[str, Any], request_text: str) -> dict[str, Any]:
        """
        모델이 스스로 100으로 줄여 넣었어도, 사용자가 100을 넘는 값을 말했으면 그 값을 적어 둡니다.

        작은 모델은 "소리 150"에 level을 100으로 넣고는 맞췄다는 말 없이 답하곤 했습니다.
        """
        if _ASKED_LEVEL_KEY in arguments or arguments.get("level") != SETTING_LEVEL_MAX:
            return arguments
        numbers = [int(number) for number in _NUMBERS.findall(request_text)]
        if len(numbers) != 1 or numbers[0] <= SETTING_LEVEL_MAX:
            return arguments
        return {**arguments, _ASKED_LEVEL_KEY: numbers[0]}

    @staticmethod
    def _request(arguments: dict[str, Any]) -> SystemSettingArguments:
        """
        모델이 준 인자를 호스트 에이전트에 보낼 모양으로 확인합니다.

        @raises ToolError: 설정의 종류와 값이 맞지 않을 때
        """
        sent = {key: value for key, value in arguments.items() if key != _ASKED_LEVEL_KEY}
        try:
            return SystemSettingArguments.model_validate(sent)
        except ValidationError as error:
            raise ToolError(_BAD_SHAPE) from error

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 설정을 어떻게 바꾸는지 적습니다."""
        try:
            target = _wanted(self._request(arguments))
        except ToolError:
            # 모양이 틀린 요청은 실행에서 거절합니다. 요약은 설정의 이름만 적습니다.
            target = str(arguments.get("setting", ""))
        return ActionSummary(title=self._spec.title, target=target)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 설정을 바꾸게 하고, 바꾼 뒤의 값을 돌려줍니다."""
        request = self._request(arguments)
        result = await self._ask(
            COMMAND_SETTINGS_SET, request, SystemSettingChangeData, action="시스템 설정을 바꾸지"
        )
        text = _changed_text(result)
        summary = _wanted(request)
        # 범위를 넘는 값을 맞춰 넣었으면, 사용자에게 그렇게 알리게 하고 활동 기록에도 남깁니다.
        asked = arguments.get(_ASKED_LEVEL_KEY)
        if isinstance(asked, int) and result.level is not None:
            edge = "최대" if asked > SETTING_LEVEL_MAX else "최소"
            text = _LIMITED.format(asked=asked, edge=edge, level=result.level) + " " + text
            summary = f"{summary} (말한 값 {asked})"
        return ToolOutput(text=text, summary=summary)
