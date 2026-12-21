"""
@file listening_settings.py
@description schema — 설정 창의 음성 탭(UI-06)이 읽고 바꾸는 듣기 설정(호출어 감도와 말소리 문턱, 호출어 일치, 대답한 뒤 이어서 듣는 시간)의 모양입니다.
@module backend.app.schemas.listening_settings
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

from shared.domain.listening import (
    FOLLOW_UP_CHOICES,
    SPEECH_THRESHOLD_MAX,
    SPEECH_THRESHOLD_MIN,
    WakeMatch,
    WakeReadiness,
    WakeSensitivity,
)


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
    @param speech_threshold: 말소리로 보는 확률의 문턱. 낮을수록 작은 소리에도 반응합니다.
    @param speech_threshold_range: 고를 수 있는 문턱의 범위(가장 작은 값, 가장 큰 값)
    @param wake_match: 받아 적은 글이 호출어와 얼마나 비슷해야 받아들이는지
    @param wake_readiness: 호출어를 알아들을 준비가 됐는지. 호출어를 받아 적는 모델을 내려받거나
        읽는 동안에는 준비 중입니다. 볼 수 없으면 비어 있습니다.
    @param adapts_speech_end: 말이 끝났다고 보는 조용함의 길이를 말버릇에 맞춰 옮기는지.
        볼 수 없거나 호스트 에이전트가 이 기능을 모르면 비어 있습니다.
    @param speech_end_seconds: 지금 말이 끝났다고 보는 조용함의 길이(초). 볼 수 없으면 비어 있습니다.
    """

    availability: ListeningAvailability
    wake_sensitivity: WakeSensitivity | None = None
    follow_up_seconds: float | None = None
    lowers_other_sounds: bool | None = None
    follow_up_choices: tuple[int, ...] = FOLLOW_UP_CHOICES
    speech_threshold: float | None = None
    speech_threshold_range: tuple[float, float] = (SPEECH_THRESHOLD_MIN, SPEECH_THRESHOLD_MAX)
    wake_match: WakeMatch | None = None
    wake_readiness: WakeReadiness | None = None
    adapts_speech_end: bool | None = None
    speech_end_seconds: float | None = None


class ListeningSettingsBody(_Schema):
    """듣기 설정을 바꾸는 요청. 적은 항목만 바꿉니다."""

    wake_sensitivity: WakeSensitivity | None = None
    follow_up_seconds: int | None = None
    # "yes"나 1 같은 값을 참으로 읽지 않습니다.
    lowers_other_sounds: StrictBool | None = None
    speech_threshold: float | None = None
    wake_match: WakeMatch | None = None
    adapts_speech_end: StrictBool | None = None

    @field_validator("speech_threshold")
    @classmethod
    def _threshold_in_range(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not SPEECH_THRESHOLD_MIN <= value <= SPEECH_THRESHOLD_MAX:
            raise ValueError("고를 수 있는 문턱이 아닙니다.")
        # 설정 창은 0.01 단위로 고릅니다.
        return round(value, 2)

    @field_validator("follow_up_seconds")
    @classmethod
    def _known_follow_up(cls, value: int | None) -> int | None:
        if value is not None and value not in FOLLOW_UP_CHOICES:
            raise ValueError("고를 수 있는 시간이 아닙니다.")
        return value
