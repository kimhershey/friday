"""
@file shell_tools.py
@description 내장 도구(SVC-BLT-07) — 셸 명령을 실행하고 출력을 돌려주는 도구입니다(PC-04).
@module backend.app.tools.shell_tools

명령은 호스트 에이전트가 돌립니다. 어떤 명령이든 사용자가 명령의 글을 보고 승인해야 돕니다(기본 2등급).
등급을 올리는 규칙은 `backend.app.services.shell_command_rules`에 있습니다.
"""

from typing import Any

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.services.shell_command_rules import grade_for_command
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolCapability, ToolGroup
from shared.protocol.host_control import (
    COMMAND_SHELL_RUN,
    PATH_MAX_CHARACTERS,
    SHELL_COMMAND_MAX_CHARACTERS,
    SHELL_MAX_SECONDS,
    ShellRunArguments,
    ShellRunData,
)

_DEFAULT_SECONDS = 60.0
# 호스트 에이전트가 명령을 끝내고 답을 보낼 때까지 더 기다려 주는 시간(초).
_HOST_MARGIN_SECONDS = 10.0
# 게이트웨이가 이 도구에 주는 시간(초). 가장 긴 명령과 그 여유보다 길어야 합니다.
_TOOL_SECONDS = SHELL_MAX_SECONDS + 2 * _HOST_MARGIN_SECONDS
_MAX_PURPOSE_CHARACTERS = 200
# 활동 기록에 남기는 출력의 길이.
_RECORDED_OUTPUT_CHARACTERS = 300

_IMPACT = "설명은 프라이데이가 적은 것입니다. 실제로 실행되는 명령은 화면에서 확인하십시오."
_NO_OUTPUT = "(출력 없음)"
_TIMED_OUT = "{seconds:g}초 안에 끝나지 않아 명령을 끝냈습니다. 그때까지의 출력입니다."
_HOST_FAILED = "명령을 실행하지 못했습니다. {detail}"


def _one_line(text: str, limit: int) -> str:
    """여러 줄의 글을 한 줄로 줄여 적습니다."""
    joined = " ".join(text.split())
    if len(joined) <= limit:
        return joined
    return joined[:limit] + "…"


# 결과 글의 첫 줄. 출력은 사용자의 화면에 따로 보이지 않으므로, 모델이 요점을 답에 담게 합니다.
_TELL_THE_OUTPUT = (
    "[안내] 이 출력은 사용자에게 보이지 않습니다. '화면에 표시되었습니다'라고 하지 말고, 사용자가 물은 것에 "
    "맞춰 아래 출력의 요점(값, 주소, 성공이나 실패)을 한두 문장으로 직접 알려 주세요."
)


def _result_text(result: ShellRunData, seconds: float) -> str:
    """명령의 결과를 모델이 읽을 글로 적습니다."""
    ending = f"종료 코드 {result.exit_code}"
    if result.is_timed_out:
        ending = _TIMED_OUT.format(seconds=seconds)
    lines = [
        _TELL_THE_OUTPUT,
        f"[셸] {result.shell_name} · [폴더] {result.working_directory} · {result.seconds:g}초",
        ending,
        "",
        "[출력]",
        result.stdout or _NO_OUTPUT,
    ]
    if result.stderr:
        lines += ["", "[오류 출력]", result.stderr]
    if result.is_output_cut:
        lines += [
            "",
            "출력이 길어 가운데를 뺐습니다. 필요한 부분만 나오게 명령을 좁혀 다시 실행하세요.",
        ]
    return "\n".join(lines)


def _recorded(result: ShellRunData) -> str:
    """활동 기록에 남길 짧은 결과를 적습니다: 어떻게 끝났는지와 출력의 앞부분."""
    ending = "시간 초과" if result.is_timed_out else f"종료 코드 {result.exit_code}"
    output = _one_line(result.stdout or result.stderr, _RECORDED_OUTPUT_CHARACTERS)
    if not output:
        return f"{ending} · {result.seconds:g}초"
    return f"{ending} · {result.seconds:g}초 · {output}"


class RunShellCommandTool(Tool):
    """셸 명령을 실행하는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        """
        self._host = host
        self._spec = ToolSpec(
            name="run_shell_command",
            title="셸 명령 실행",
            description=(
                "이 PC의 셸에서 명령을 실행하고 출력과 종료 코드를 돌려줍니다. Windows에서는 PowerShell, "
                "그 밖에서는 sh입니다. 전용 도구가 없는 일에만 쓰고, 언제나 사용자의 승인을 받은 뒤 실행됩니다. "
                "입력을 기다리는 명령과 창을 띄우는 프로그램에는 쓰지 않습니다. 출력이 길면 필요한 부분만 "
                "나오게 명령을 짭니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "셸에 그대로 넘길 명령.",
                        "minLength": 1,
                        "maxLength": SHELL_COMMAND_MAX_CHARACTERS,
                    },
                    "purpose": {
                        "type": "string",
                        "description": (
                            "이 명령이 무엇을 하는지 한 문장으로. 승인을 물을 때 사용자에게 보이고 "
                            "음성으로 읽힙니다."
                        ),
                        "minLength": 1,
                        "maxLength": _MAX_PURPOSE_CHARACTERS,
                    },
                    "working_directory": {
                        "type": "string",
                        "description": "명령을 돌릴 폴더의 전체 경로. 비우면 사용자 폴더(~)입니다.",
                        "minLength": 1,
                        "maxLength": PATH_MAX_CHARACTERS,
                    },
                    "timeout_seconds": {
                        "type": "number",
                        "description": (
                            f"이 시간(초)이 지나면 명령을 끝냅니다. 비우면 {_DEFAULT_SECONDS:g}초입니다."
                        ),
                        "minimum": 1,
                        "maximum": SHELL_MAX_SECONDS,
                    },
                },
                "required": ["command", "purpose"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.REVERSIBLE,
            group=ToolGroup.SHELL,
            location=ExecutionLocation.HOST_AGENT,
            capabilities=frozenset({ToolCapability.SHELL}),
            timeout_seconds=_TOOL_SECONDS,
            # 명령의 출력에는 파일이나 웹에서 온 글이 섞일 수 있어 믿지 않는 자료로 넘깁니다.
            reads_external=True,
            sensitive=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """지우거나 밖으로 보내는 명령은 3등급으로, 금지 목록의 명령은 4등급으로 올립니다."""
        return grade_for_command(str(arguments["command"]))

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 하려는 명령인지와, 실제 명령의 글을 적습니다."""
        return ActionSummary(
            title=self._spec.title,
            target=str(arguments["purpose"]).strip(),
            impact=_IMPACT,
            detail=str(arguments["command"]),
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 명령을 돌리게 하고 결과를 글로 돌려줍니다."""
        seconds = float(arguments.get("timeout_seconds") or _DEFAULT_SECONDS)
        request = ShellRunArguments(
            command=str(arguments["command"]),
            working_directory=arguments.get("working_directory") or None,
            seconds=seconds,
        )
        try:
            result = await self._host.run(
                COMMAND_SHELL_RUN,
                request,
                ShellRunData,
                timeout_seconds=seconds + _HOST_MARGIN_SECONDS,
            )
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(detail=error.detail)) from error
        # 종료 코드가 0이 아니어도 명령은 돈 것이므로 실패로 치지 않고, 코드와 출력을 그대로 알립니다.
        return ToolOutput(text=_result_text(result, seconds), summary=_recorded(result))
