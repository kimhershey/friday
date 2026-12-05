"""
@file audio_devices.py
@description schema — 첫 설정 화면의 "마이크와 스피커" 단계(UI-18)가 읽고 바꾸는 소리 장치의 모양입니다.
@module backend.app.schemas.audio_devices
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.voice import LEVEL_MAX, LEVEL_MIN
from shared.protocol.host_audio import DEVICE_NAME_MAX_CHARACTERS

_DeviceName = Annotated[str, Field(max_length=DEVICE_NAME_MAX_CHARACTERS)]


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AudioAvailability(StrEnum):
    """소리 장치를 볼 수 있는지."""

    READY = "ready"  # 호스트 에이전트가 소리 장치를 쓰고 있음
    HOST_OFFLINE = "host_offline"  # 호스트 에이전트가 붙어 있지 않음
    NO_AUDIO = "no_audio"  # 호스트 에이전트가 소리 장치 없이 돌고 있음


class AudioDevicesView(_Schema):
    """
    소리 장치의 지금 상태.

    @param availability: 소리 장치를 볼 수 있는지. 볼 수 없으면 나머지는 빈 값입니다.
    @param inputs: 고를 수 있는 마이크 장치의 이름
    @param outputs: 고를 수 있는 스피커 장치의 이름
    @param input: 지금 쓰는 마이크 장치. 빈 글이면 운영체제의 기본 장치
    @param output: 지금 쓰는 스피커 장치. 빈 글이면 운영체제의 기본 장치
    @param microphone_open: 마이크가 열려 소리가 들어오고 있는지
    @param microphone_level: 방금 1초쯤 사이에 마이크로 들어온 가장 큰 소리(0~255)
    """

    availability: AudioAvailability
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    input: str = ""
    output: str = ""
    microphone_open: bool = False
    microphone_level: Annotated[int, Field(ge=LEVEL_MIN, le=LEVEL_MAX)] = LEVEL_MIN


class AudioDevicesBody(_Schema):
    """
    쓸 장치를 바꾸는 요청. 적지 않은 쪽은 그대로 둡니다.

    @param input: 바꿀 마이크 장치. 빈 글이면 운영체제의 기본 장치
    @param output: 바꿀 스피커 장치. 빈 글이면 운영체제의 기본 장치
    """

    input: _DeviceName | None = None
    output: _DeviceName | None = None


class AudioTestToneView(_Schema):
    """
    시험 소리를 낸 결과.

    @param seconds: 낸 소리의 길이(초)
    """

    seconds: float
