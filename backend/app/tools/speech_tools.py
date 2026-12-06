"""
@file speech_tools.py
@description 내장 도구(SVC-BLT) — 말이나 글로 프라이데이가 말하는 속도와 음량을 바꿉니다(VR-14).
@module backend.app.tools.speech_tools

"천천히 말해 줘", "더 크게" 같은 말에 한 단계씩 옮기고, 바꾼 값은 설정에 남습니다. 말하기는 문장마다 값을 읽으므로
바꿨다고 알리는 말부터 새 속도와 음량으로 나갑니다.
PC 전체의 소리 크기는 이 도구가 아니라 시스템 설정 도구가 바꿉니다.
"""

from typing import Any

from backend.app.schemas.voice_output import (
    SPEED_LEVELS,
    VOLUME_LEVELS,
    StyleStep,
    VoiceOutputView,
)
from backend.app.services.voice_output_service import VoiceOutputService
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import PermissionGrade, ToolGroup

# 모델이 고르는 값과 옮기는 방향의 짝.
_SPEED_STEPS = {"slower": StyleStep.DOWN, "faster": StyleStep.UP, "normal": StyleStep.RESET}
_VOLUME_STEPS = {"quieter": StyleStep.DOWN, "louder": StyleStep.UP, "normal": StyleStep.RESET}
_SPEED_WORDS = {"slower": "느리게", "faster": "빠르게", "normal": "보통으로"}
_VOLUME_WORDS = {"quieter": "작게", "louder": "크게", "normal": "보통으로"}

_NOTHING_CHOSEN = "speed와 volume 가운데 하나는 넣어야 합니다."
_SPEED_AT_END = "말하는 속도는 이미 가장 {word} 맞춰져 있습니다."
_VOLUME_AT_END = "말하는 음량은 이미 가장 {word} 맞춰져 있습니다."
_SPEED_DONE = "말하는 속도를 {speed}배로 맞췄습니다."
_VOLUME_DONE = "말하는 음량을 {percent}퍼센트로 맞췄습니다."
_FROM_NOW = "지금부터 그렇게 말합니다."


class SetSpeechStyleTool(Tool):
    """프라이데이가 말하는 속도와 음량을 바꾸는 도구(VR-14)."""

    def __init__(self, *, voice_output: VoiceOutputService) -> None:
        """
        @param voice_output: 말하는 속도와 음량의 서비스
        """
        self._voice_output = voice_output
        self._spec = ToolSpec(
            name="set_speech_style",
            title="말하는 속도와 음량 바꾸기",
            description=(
                '프라이데이의 목소리가 말하는 속도나 음량을 한 단계 바꿉니다. "천천히 말해 줘"는 '
                'speed에 slower를, "빨리 말해 줘"는 faster를, "더 크게 말해 줘"는 volume에 louder를, '
                '"목소리 좀 줄여 줘"는 quieter를 넣습니다. 처음 값으로 돌리려면 normal을 넣습니다. '
                "PC 전체의 소리 크기는 이 도구가 아니라 시스템 설정 도구로 바꿉니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "speed": {
                        "type": "string",
                        "enum": list(_SPEED_STEPS),
                        "description": "말하는 속도를 옮기는 방향",
                    },
                    "volume": {
                        "type": "string",
                        "enum": list(_VOLUME_STEPS),
                        "description": "말하는 음량을 옮기는 방향",
                    },
                },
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
        """무엇을 어느 쪽으로 바꾸려는지 요약합니다."""
        changes: list[str] = []
        if "speed" in arguments:
            changes.append(f"속도 {_SPEED_WORDS[arguments['speed']]}")
        if "volume" in arguments:
            changes.append(f"음량 {_VOLUME_WORDS[arguments['volume']]}")
        return ActionSummary(title="말하는 방식 바꾸기", target=", ".join(changes) or None)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """속도나 음량을 한 단계 옮기고, 바뀐 값을 알립니다."""
        speed_choice: str | None = arguments.get("speed")
        volume_choice: str | None = arguments.get("volume")
        if speed_choice is None and volume_choice is None:
            raise ToolError(_NOTHING_CHOSEN)

        before = await self._voice_output.get_settings()
        after = await self._voice_output.step(
            speed=_SPEED_STEPS[speed_choice] if speed_choice is not None else None,
            volume=_VOLUME_STEPS[volume_choice] if volume_choice is not None else None,
        )

        # 바뀐 것과 끝에 닿아 바뀌지 않은 것을 따로 알립니다.
        lines: list[str] = []
        if speed_choice is not None:
            lines.append(_speed_line(speed_choice, before, after))
        if volume_choice is not None:
            lines.append(_volume_line(volume_choice, before, after))
        has_changed = before != after
        if has_changed:
            lines.append(_FROM_NOW)
        summary = "말하는 방식 바꿈" if has_changed else "바꿀 것 없음"
        return ToolOutput(text=" ".join(lines), summary=summary)


def _speed_line(choice: str, before: VoiceOutputView, after: VoiceOutputView) -> str:
    """속도를 어떻게 했는지 한 문장으로 적습니다."""
    is_at_end = before.speed == after.speed and after.speed in (SPEED_LEVELS[0], SPEED_LEVELS[-1])
    if is_at_end and choice != "normal":
        return _SPEED_AT_END.format(word=_SPEED_WORDS[choice])
    return _SPEED_DONE.format(speed=f"{after.speed:g}")


def _volume_line(choice: str, before: VoiceOutputView, after: VoiceOutputView) -> str:
    """음량을 어떻게 했는지 한 문장으로 적습니다."""
    is_at_end = before.volume == after.volume and after.volume in (
        VOLUME_LEVELS[0],
        VOLUME_LEVELS[-1],
    )
    if is_at_end and choice != "normal":
        return _VOLUME_AT_END.format(word=_VOLUME_WORDS[choice])
    return _VOLUME_DONE.format(percent=round(after.volume * 100))
