"""
@file voice_output.py
@description schema — 프라이데이가 말하는 속도와 음량(VR-14), 글로 물은 답도 읽을지(VR-20)의 요청과 응답 모양, 고를 수 있는 단계입니다.
@module backend.app.schemas.voice_output

속도와 음량은 정해 둔 단계 가운데 하나입니다. 설정 창은 단계를 고르고, 말("천천히 말해 줘",
"더 크게")은 한 단계씩 옮깁니다. 속도는 음성 합성 서버가 맞추고, 음량은 백엔드가 만든 소리에 곱합니다.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

# 고를 수 있는 속도(1이 보통)와 음량(1이 만든 소리 그대로). 낮은 것부터 적습니다.
SPEED_LEVELS = (0.7, 0.85, 1.0, 1.15, 1.3, 1.5)
VOLUME_LEVELS = (0.4, 0.6, 0.8, 1.0, 1.2, 1.4)
DEFAULT_SPEED = 1.0
DEFAULT_VOLUME = 1.0


class StyleStep(StrEnum):
    """말로 속도나 음량을 바꾸는 방향."""

    DOWN = "down"
    UP = "up"
    # 처음 값으로 되돌립니다.
    RESET = "reset"


def nearest_level(value: float, levels: tuple[float, ...]) -> float:
    """
    값에 가장 가까운 단계를 고릅니다.

    @param value: 볼 값
    @param levels: 고를 수 있는 단계(낮은 것부터)
    @returns: 가장 가까운 단계
    """
    return min(levels, key=lambda level: abs(level - value))


def step_level(current: float, step: StyleStep, levels: tuple[float, ...], default: float) -> float:
    """
    지금 값에서 한 단계 옮긴 값을 정합니다. 끝에서는 그대로입니다.

    @param current: 지금 값
    @param step: 옮기는 방향
    @param levels: 고를 수 있는 단계(낮은 것부터)
    @param default: 처음 값
    @returns: 옮긴 뒤의 값
    """
    if step is StyleStep.RESET:
        return default
    index = levels.index(nearest_level(current, levels))
    moved = index + 1 if step is StyleStep.UP else index - 1
    return levels[max(0, min(len(levels) - 1, moved))]


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class VoiceOutputView(_Schema):
    """
    프라이데이가 말하는 방식의 설정.

    @param speed: 말하는 속도(1이 보통)
    @param volume: 말하는 음량(1이 만든 소리 그대로)
    @param reads_typed_answers: 화면에 글로 물은 질문의 답도 소리 내어 읽을지(VR-20). 처음에는 꺼져 있습니다.
    """

    speed: float
    volume: float
    reads_typed_answers: bool = False


class VoiceOutputBody(_Schema):
    """말하는 방식을 바꾸는 요청. 적은 항목만 바꿉니다."""

    speed: float | None = None
    volume: float | None = None
    # "yes"나 1 같은 값을 참으로 읽지 않습니다.
    reads_typed_answers: StrictBool | None = None

    @field_validator("speed")
    @classmethod
    def _known_speed(cls, value: float | None) -> float | None:
        if value is not None and value not in SPEED_LEVELS:
            raise ValueError("고를 수 있는 속도가 아닙니다.")
        return value

    @field_validator("volume")
    @classmethod
    def _known_volume(cls, value: float | None) -> float | None:
        if value is not None and value not in VOLUME_LEVELS:
            raise ValueError("고를 수 있는 음량이 아닙니다.")
        return value
