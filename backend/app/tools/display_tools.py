"""
@file display_tools.py
@description 내장 도구(SVC-BLT) — 말이나 글로 프라이데이의 화면을 열고 닫고, 기능 창을 열고 닫고, 듣기를 끄고 켜고, 프라이데이를 끝냅니다.
@module backend.app.tools.display_tools

기본은 최소화·음성 모드라, 화면을 여는 길이 말에도 있어야 합니다(UI-13, UI-14, UI-17).
듣기를 끄는 것은 트레이와 단축키의 음소거와 같은 일입니다(VO-08). 끈 뒤에는 말로 다시 켤 수 없으므로
결과의 글에 다시 켜는 길을 적어 모델이 사용자에게 알리게 합니다.
프라이데이를 끝내는 것은 트레이의 "종료"와 같은 일입니다. 이름이 비슷한 PC 전원 도구(control_power)로
PC가 꺼지지 않도록 따로 둡니다. 프라이데이를 다시 시작하는 길은 없으므로, 끈 뒤에 다시 켜는 길을 알립니다.
"""

import re
from typing import Any, Protocol

from backend.app.core.errors import ApiError
from backend.app.schemas.display_options import (
    DisplayOptionsAvailability,
    DisplayOptionsBody,
    DisplayOptionsView,
)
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
from shared.config.paths import runtime_root
from shared.domain.display import FeatureWindow, MarkMonitor, ScreenMode
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_audio import COMMAND_VOICE_SET_MUTED, VoiceMuteArguments, VoiceMuteData
from shared.protocol.host_control import NoArguments
from shared.protocol.host_quit import COMMAND_FRIDAY_QUIT, FridayQuitData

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
_QUIT_DONE = (
    "{seconds:.0f}초 뒤에 프라이데이를 끕니다. PC는 끄지 않습니다. 끈 뒤에는 말로 다시 켤 수 없고, "
    "{restart} 짧게 알려 주세요."
)
# 다시 켜는 방법. 설치 파일로 설치한 프라이데이는 시작 메뉴에 있고, 저장소에서 설치한 것은 작업 스케줄러의 작업으로 뜹니다.
_RESTART_INSTALLED = "다시 켜려면 시작 메뉴의 FRIDAY를 실행해야 하고, 자동 시작을 켜 두었으면 PC에 다시 로그온해도 켜진다고"
_RESTART_SOURCE = "다시 켜려면 PC에 다시 로그온하거나 작업 스케줄러의 FRIDAY 작업을 실행해야 한다고"
_QUIT_FAILED = "프라이데이를 끄지 못했습니다: {detail}"
# 다시 시작하라는 말. 프라이데이를 다시 시작하는 기능은 없으므로 끄기만 하지 않습니다.
_ASKS_RESTART = re.compile(r"재시작|다시\s*시작|다시\s*켜|리부트|restart|reboot", re.IGNORECASE)
_NO_RESTART = (
    "프라이데이를 끄지 않았습니다. 사용자는 프라이데이를 다시 시작하라고 했는데, 그런 기능은 없습니다. "
    "도구를 더 쓰지 말고, 다시 시작은 할 수 없으며 필요하면 '프라이데이 종료'로 끈 뒤 다시 켜야 한다고 답하세요."
)


# 프라이데이 화면을 옮길 모니터를 고르는 말. other는 지금과 다른 모니터입니다.
_OTHER_MONITOR = "other"
_MONITOR_NAMES = {
    MarkMonitor.PRIMARY: "주 모니터(1번)",
    MarkMonitor.SECOND: "2번 모니터",
    MarkMonitor.THIRD: "3번 모니터",
    MarkMonitor.FOURTH: "4번 모니터",
}
_MOVED = (
    "프라이데이 화면과 마크를 {monitor}에 띄웁니다. 그 모니터가 없으면 주 모니터에 그대로 뜹니다. "
    "설정 창의 화면 탭에서 고른 모니터도 같이 바뀝니다."
)
_NOT_MOVED = "프라이데이 화면을 옮기지 못했습니다: {detail}"
_OPTIONS_AWAY = {
    DisplayOptionsAvailability.HOST_OFFLINE: "호스트 에이전트가 붙어 있지 않습니다.",
    DisplayOptionsAvailability.UNSUPPORTED: "호스트 에이전트가 표시 창 없이 돌고 있습니다.",
}


class DisplayOptions(Protocol):
    """표시 창의 설정을 읽고 바꾸는 쪽(설정 창의 화면 탭과 같은 서비스)."""

    async def read(self) -> DisplayOptionsView:
        """지금 쓰는 값을 읽습니다."""
        ...

    async def update(self, body: DisplayOptionsBody) -> DisplayOptionsView:
        """적은 항목만 바꿉니다."""
        ...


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
                '프라이데이의 주 화면을 열거나 최소화합니다. 사용자가 "프라이데이 화면 열어", '
                '"프라이데이 최대화", "화면 열어 줘", "화면 보여 줘"라고 하면 maximized, "프라이데이 최소화", '
                '"화면 닫아 줘", "최소화해 줘", "화면 내려 줘"라고 하면 minimized를 넣습니다. '
                "프라이데이의 창은 창 배치(arrange_window)가 아니라 이 도구로 다룹니다. "
                "다른 프로그램의 창에는 쓰지 않습니다."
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


class MoveFridayScreenTool(Tool):
    """프라이데이 화면(마크와 주 화면)을 다른 모니터로 옮기는 도구(UI-12)."""

    def __init__(self, *, options: DisplayOptions) -> None:
        """
        @param options: 표시 창의 설정을 읽고 바꾸는 서비스
        """
        self._options = options
        self._spec = ToolSpec(
            name="move_friday_screen",
            title="프라이데이 화면 옮기기",
            description=(
                "프라이데이 자신의 화면(마크와 주 화면)을 띄울 모니터를 바꿉니다. 사용자가 "
                '"프라이데이 화면 2번 모니터로", "프라이데이 다른 모니터로 옮겨"라고 하면 씁니다. '
                "다른 프로그램의 창을 옮길 때는 arrange_window를 씁니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "monitor": {
                        "type": "string",
                        "enum": [*(monitor.value for monitor in MarkMonitor), _OTHER_MONITOR],
                        "description": (
                            "primary는 주 모니터(1번), second는 2번, third는 3번, fourth는 4번 모니터, "
                            "other는 지금과 다른 모니터"
                        ),
                    }
                },
                "required": ["monitor"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.DISPLAY,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 모니터로 옮기는지 적습니다."""
        chosen = str(arguments["monitor"])
        target = "다른 모니터" if chosen == _OTHER_MONITOR else _MONITOR_NAMES[MarkMonitor(chosen)]
        return ActionSummary(title=self._spec.title, target=target)

    async def _target(self, chosen: str) -> MarkMonitor:
        """고른 말을 모니터로 바꿉니다. other는 지금 쓰는 모니터의 반대입니다."""
        if chosen != _OTHER_MONITOR:
            return MarkMonitor(chosen)
        now = await self._options.read()
        self._check(now)
        # 주 모니터에 있으면 2번으로, 그 밖의 모니터에 있으면 주 모니터로 옮깁니다.
        is_on_primary = now.mark_monitor in (None, MarkMonitor.PRIMARY)
        return MarkMonitor.SECOND if is_on_primary else MarkMonitor.PRIMARY

    @staticmethod
    def _check(view: DisplayOptionsView) -> None:
        """호스트 에이전트가 표시 창의 설정을 다룰 수 없으면 알립니다."""
        if view.availability in _OPTIONS_AWAY:
            raise ToolError(_NOT_MOVED.format(detail=_OPTIONS_AWAY[view.availability]))

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """마크를 띄울 모니터를 바꿉니다. 설정 창에서 고른 것과 같이 적어 둡니다."""
        try:
            target = await self._target(str(arguments["monitor"]))
            view = await self._options.update(DisplayOptionsBody(mark_monitor=target))
        except ApiError as error:
            raise ToolError(_NOT_MOVED.format(detail=error.detail)) from error
        self._check(view)
        name = _MONITOR_NAMES[view.mark_monitor or target]
        return ToolOutput(text=_MOVED.format(monitor=name), summary=name)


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
                f"{_NO_WINDOW}을 넣습니다. 창을 열면 프라이데이 화면도 함께 열립니다. "
                "기능 창의 이름 없이 '프라이데이 화면 열어'라고만 하면 이 도구가 아니라 "
                "set_screen_mode를 씁니다."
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


class QuitFridayTool(Tool):
    """프라이데이를 끝내는 도구. 트레이의 "종료"와 같은 일입니다."""

    def __init__(self, *, host: HostControlService) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        """
        self._host = host
        self._spec = ToolSpec(
            name="quit_friday",
            title="프라이데이 종료",
            description=(
                '프라이데이 자신을 끕니다(프라이데이의 모든 부분이 내려갑니다). 사용자가 "프라이데이 종료", '
                '"프라이데이 꺼 줘", "프라이데이 그만 끝내"처럼 프라이데이를 끄라고 할 때 씁니다. '
                "PC는 끄지 않습니다(PC를 끄는 것은 control_power). 끈 뒤에는 말로 다시 켤 수 없습니다. "
                '프라이데이를 다시 시작하는 기능은 없으므로, "프라이데이 재시작"에는 이 도구도 '
                "control_power도 쓰지 말고, 다시 시작은 할 수 없으며 껐다가 다시 켜야 한다고 답합니다."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            base_grade=PermissionGrade.REVERSIBLE,
            group=ToolGroup.DISPLAY,
            location=ExecutionLocation.HOST_AGENT,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """다시 시작하라는 말에는 끄기만 하고 말지 않습니다(다시 켜는 길이 없습니다)."""
        return _NO_RESTART if _ASKS_RESTART.search(request_text) else None

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 하는지와, 끈 뒤에 말로 다시 켤 수 없음을 적습니다."""
        return ActionSummary(
            title="프라이데이 종료",
            impact="PC는 그대로 둡니다. 끈 뒤에는 말로 다시 켤 수 없습니다.",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 잠시 뒤 프라이데이를 끝내게 합니다."""
        try:
            result = await self._host.run(
                COMMAND_FRIDAY_QUIT, NoArguments(), FridayQuitData, timeout_seconds=_SECONDS
            )
        except HostControlError as error:
            raise ToolError(_QUIT_FAILED.format(detail=error.detail)) from error
        restart = _RESTART_SOURCE if runtime_root() is None else _RESTART_INSTALLED
        return ToolOutput(
            text=_QUIT_DONE.format(seconds=result.delay_seconds, restart=restart),
            summary="프라이데이 종료",
        )
