"""
@file voice_status.py
@description 음성 대화(SVC-VOICE) — 음성 상태와 화면 모드를 화면에 알리는 API의 모양입니다.
@module backend.app.schemas.voice_status

상태는 부호로만 보내고, 화면에 보일 문구는 웹이 고릅니다.
"""

from pydantic import BaseModel, ConfigDict

from shared.domain.display import ScreenMode
from shared.domain.voice import LevelSource, VoiceState

# 상태 스트림의 사건 이름.
EVENT_VOICE = "voice"
EVENT_DISPLAY = "display"
EVENT_LEVEL = "level"


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class VoiceStatus(_Schema):
    """
    화면에 알리는 음성 상태.

    @param state: 여덟 가지 상태 가운데 하나
    @param follow_up_seconds: 후속 대기 중이면 호출어 없이 기다리는 시간(초). 그 밖에는 None
    """

    state: VoiceState
    follow_up_seconds: float | None = None


class DisplayStatus(_Schema):
    """
    화면 표시의 상태.

    @param mode: 화면 모드
    """

    mode: ScreenMode


class LevelSample(_Schema):
    """
    막대를 움직일 소리 크기 측정값 하나.

    @param source: 잰 곳
    @param overall: 전체 크기(0~255)
    @param bands: 낮은 대역부터 높은 대역까지의 크기(0~255)
    """

    source: LevelSource
    overall: int
    bands: list[int]


class VoiceStatusSnapshot(_Schema):
    """
    지금의 음성 상태와 화면 모드.

    @param voice: 음성 상태
    @param display: 화면 표시의 상태
    """

    voice: VoiceStatus
    display: DisplayStatus


class ScreenModeBody(_Schema):
    """
    화면 모드를 바꾸는 요청.

    @param mode: 바꿀 화면 모드
    """

    mode: ScreenMode
