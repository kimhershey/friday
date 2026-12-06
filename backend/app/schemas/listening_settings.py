"""
@file listening_settings.py
@description schema — 설정 창의 음성 탭(UI-06)이 읽고 바꾸는 듣기 설정(호출어 감도, 대답한 뒤 이어서 듣는 시간)의 모양입니다.
@module backend.app.schemas.listening_settings
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

from shared.domain.listening import FOLLOW_UP_CHOICES, WakeSensitivity


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ListeningAvailability(StrEnum):
    """듣기 설정을 볼 수 있는지."""

    READY = "ready"  # 호스트 에이전트가 알리고 바꿀 수 있음
    HOST_OFFLINE = "host_offline"  # 호스트 에이전트가 붙어 있지 않음
    UNSUPPORTED = "unsupported"  # 호스트 에이전트가 소리 장치 없이 돌고 있음


class ListeningSettingsView(_Schema):
    """
    듣기 설정의 지금 상태. 호스트 에이전트가 지금 쓰고 있는 값입니다.

    @param availability: 설정을 볼 수 있는지. 볼 수 없으면 값이 비어 있습니다.
    @param wake_sensitivity: 호출어 감도
    @param follow_up_seconds: 대답한 뒤 호출어 없이 이어서 듣는 시간(초). 0이면 이어서 듣지 않습니다.
    @param follow_up_choices: 고를 수 있는 이어서 듣는 시간(초)
    @param lowers_other_sounds: 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮추는지(VR-17).
        볼 수 없거나 이 PC에서 다른 프로그램의 음량을 다룰 수 없으면 비어 있습니다.
    """

    availability: ListeningAvailability
    wake_sensitivity: WakeSensitivity | None = None
    follow_up_seconds: float | None = None
    lowers_other_sounds: bool | None = None
    follow_up_choices: tuple[int, ...] = FOLLOW_UP_CHOICES


class ListeningSettingsBody(_Schema):
    """듣기 설정을 바꾸는 요청. 적은 항목만 바꿉니다."""

    wake_sensitivity: WakeSensitivity | None = None
    follow_up_seconds: int | None = None
    # "yes"나 1 같은 값을 참으로 읽지 않습니다.
    lowers_other_sounds: StrictBool | None = None

    @field_validator("follow_up_seconds")
    @classmethod
    def _known_follow_up(cls, value: int | None) -> int | None:
        if value is not None and value not in FOLLOW_UP_CHOICES:
            raise ValueError("고를 수 있는 시간이 아닙니다.")
        return value
