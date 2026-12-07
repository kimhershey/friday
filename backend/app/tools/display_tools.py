"""
@file display_tools.py
@description 내장 도구(SVC-BLT) — 말이나 글로 프라이데이의 화면을 열고 닫고, 기능 창을 열고 닫고, 듣기를 끄고 켭니다.
@module backend.app.tools.display_tools

기본은 최소화·음성 모드라, 화면을 여는 길이 말에도 있어야 합니다(UI-13, UI-14, UI-17).
듣기를 끄는 것은 트레이와 단축키의 음소거와 같은 일입니다(VO-08). 끈 뒤에는 말로 다시 켤 수 없으므로
결과의 글에 다시 켜는 길을 적어 모델이 사용자에게 알리게 합니다.
"""

from typing import Any

from backend.app.services.display_service import DisplayService
from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.display import FeatureWindow, ScreenMode
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_audio import COMMAND_VOICE_SET_MUTED, VoiceMuteArguments, VoiceMuteData

# 호스트 에이전트의 답을 기다리는 시간(초).
_SECONDS = 5.0

_MODE_TITLES = {ScreenMode.MAXIMIZED: "화면 열기", ScreenMode.MINIMIZED: "화면 최소화"}
_MODE_DONE = {
    ScreenMode.MAXIMIZED: "프라이데이 화면을 열었습니다.",
    ScreenMode.MINIMIZED: "프라이데이 화면을 최소화했습니다.",
}
_WINDOW_TITLES = {
    FeatureWindow.MODELS: "모델 창",
    FeatureWindow.MEMORY: "기억 창",
    FeatureWindow.APPROVALS: "승인과 권한 창",
    FeatureWindow.JOBS: "작업 창",
    FeatureWindow.ACTIVITY: "활동 기록 창",
    FeatureWindow.TOOLS: "도구 창",
    FeatureWindow.SCHEDULES: "예약 창",
    FeatureWindow.TRAINING_DATA: "학습 데이터 창",
    FeatureWindow.SETTINGS: "설정 창",
}
# 기능 창을 닫으라는 뜻으로 window에 넣는 값.
_NO_WINDOW = "none"
_MUTED_DONE = (
    "듣기를 껐습니다. 이제 불러도 듣지 않습니다. 다시 켜려면 음소거 단축키를 누르거나 "
    "트레이 아이콘의 음소거를 눌러야 한다고 사용자에게 알려 주세요."
)
_UNMUTED_DONE = "듣기를 다시 켰습니다."
_HOST_FAILED = "듣기를 바꾸지 못했습니다: {detail}"


class _DisplayTool(Tool):
    """화면을 다루는 도구의 공통 부분."""

    def __init__(self, *, display: DisplayService, spec: ToolSpec) -> None:
        """
        @param display: 화면 표시 서비스
        @param spec: 도구의 등록 항목
        """
        self._display = display
        self._spec = spec

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec


class SetScreenModeTool(_DisplayTool):
    """프라이데이 화면을 열거나 최소화하는 도구(UI-13)."""

    def __init__(self, *, display: DisplayService) -> None:
        spec = ToolSpec(
            name="set_screen_mode",
            title="프라이데이 화면 열고 닫기",
            description=(
                '프라이데이의 주 화면을 열거나 최소화합니다. 사용자가 "화면 열어 줘", '
                '"화면 보여 줘"라고 하면 maximized, "화면 닫아 줘", "최소화해 줘", '
                '"화면 내려 줘"라고 하면 minimized를 넣습니다. 다른 프로그램의 창에는 쓰지 않습니다.'
            ),
            parameters={
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": [mode.value for mode in ScreenMode],
                        "description": "여는 것은 maximized, 최소화는 minimized",
                    }
                },
                "required": ["mode"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.DISPLAY,
        )
        super().__init__(display=display, spec=spec)

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """화면을 어떻게 바꾸려는지 요약합니다."""
        mode = ScreenMode(str(arguments["mode"]))
        return ActionSummary(title=_MODE_TITLES[mode])

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """화면 모드를 바꿉니다."""
        mode = ScreenMode(str(arguments["mode"]))
        await self._display.set_mode(mode)
        return ToolOutput(text=_MODE_DONE[mode], summary=_MODE_TITLES[mode])


class ShowWindowTool(_DisplayTool):
    """주 화면의 기능 창을 열거나 닫는 도구(UI-17)."""

    def __init__(self, *, display: DisplayService) -> None:
        names = ", ".join(f"{window.value}({title})" for window, title in _WINDOW_TITLES.items())
        spec = ToolSpec(
            name="show_window",
            title="기능 창 열고 닫기",
            description=(
                '프라이데이의 기능 창을 엽니다. 사용자가 "설정 열어 줘", "예약 창 보여 줘"처럼 '
                f"말하면 window에 창의 이름을 넣습니다: {names}. 열려 있는 기능 창을 닫으라고 하면 "
                f"{_NO_WINDOW}을 넣습니다. 창을 열면 프라이데이 화면도 함께 열립니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "window": {
                        "type": "string",
                        "enum": [window.value for window in FeatureWindow] + [_NO_WINDOW],
                        "description": f"열 기능 창의 이름. 닫으려면 {_NO_WINDOW}",
                    }
                },
                "required": ["window"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.DISPLAY,
        )
        super().__init__(display=display, spec=spec)

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 창을 열거나 닫으려는지 요약합니다."""
        name = str(arguments["window"])
        if name == _NO_WINDOW:
            return ActionSummary(title="기능 창 닫기")
        return ActionSummary(title="기능 창 열기", target=_WINDOW_TITLES[FeatureWindow(name)])

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """기능 창을 열거나 닫습니다."""
        name = str(arguments["window"])
        if name == _NO_WINDOW:
            self._display.close_window()
            return ToolOutput(text="열려 있던 기능 창을 닫았습니다.", summary="기능 창 닫기")

        window = FeatureWindow(name)
        await self._display.show_window(window)
        title = _WINDOW_TITLES[window]
        return ToolOutput(text=f"{title}을 열었습니다.", summary=title)


class SetListeningTool(Tool):
    """프라이데이의 듣기를 끄고 켜는 도구(VO-08)."""

    def __init__(self, *, host: HostControlService) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        """
        self._host = host
        self._spec = ToolSpec(
            name="set_listening",
            title="듣기 끄고 켜기",
            description=(
                '프라이데이가 마이크로 듣는 것을 끄거나 켭니다. 사용자가 "듣지 마", '
                '"마이크 꺼 줘", "프라이데이 음소거해 줘"라고 하면 listening에 false를, '
                '글로 "다시 들어 줘"라고 하면 true를 넣습니다. PC의 소리를 끄는 음소거는 '
                "이 도구가 아니라 시스템 설정 도구로 합니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "listening": {
                        "type": "boolean",
                        "description": "듣게 하려면 true, 듣지 않게 하려면 false",
                    }
                },
                "required": ["listening"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.DISPLAY,
            location=ExecutionLocation.HOST_AGENT,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """듣기를 어떻게 바꾸려는지 요약합니다."""
        if bool(arguments["listening"]):
            return ActionSummary(title="듣기 켜기")
        return ActionSummary(
            title="듣기 끄기",
            impact="다시 켜려면 음소거 단축키나 트레이 아이콘을 써야 합니다.",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 듣기를 끄거나 켜게 합니다."""
        is_muted = not bool(arguments["listening"])
        try:
            result = await self._host.run(
                COMMAND_VOICE_SET_MUTED,
                VoiceMuteArguments(is_muted=is_muted),
                VoiceMuteData,
                timeout_seconds=_SECONDS,
            )
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(detail=error.detail)) from error

        if result.is_muted:
            return ToolOutput(text=_MUTED_DONE, summary="듣기 끔")
        return ToolOutput(text=_UNMUTED_DONE, summary="듣기 켬")
