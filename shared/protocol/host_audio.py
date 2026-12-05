"""
@file host_audio.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 소리 장치를 묻고, 고르고, 시험 소리를 내게 하는 메시지입니다(IF-03, HST-AUD).
@module shared.protocol.host_audio

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
장치는 이름으로 가리킵니다. 빈 글은 운영체제의 기본 장치입니다.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.voice import LEVEL_MAX, LEVEL_MIN

# 명령 이름.
COMMAND_AUDIO_STATUS = "audio.status"
COMMAND_AUDIO_SELECT = "audio.select"
COMMAND_AUDIO_TEST_TONE = "audio.test_tone"

# 장치 이름 하나의 최대 길이(글자)와, 한 번에 싣는 장치의 최대 수.
DEVICE_NAME_MAX_CHARACTERS = 200
DEVICES_MAX = 64

_DeviceName = Annotated[str, Field(max_length=DEVICE_NAME_MAX_CHARACTERS)]
_DeviceNames = Annotated[list[_DeviceName], Field(max_length=DEVICES_MAX)]
_Level = Annotated[int, Field(ge=LEVEL_MIN, le=LEVEL_MAX)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AudioStatusData(_Message):
    """
    소리 장치의 지금 상태.

    @param inputs: 고를 수 있는 마이크 장치의 이름
    @param outputs: 고를 수 있는 스피커 장치의 이름
    @param input: 지금 쓰는 마이크 장치. 빈 글이면 운영체제의 기본 장치
    @param output: 지금 쓰는 스피커 장치. 빈 글이면 운영체제의 기본 장치
    @param microphone_open: 마이크가 열려 소리가 들어오고 있는지
    @param microphone_level: 방금 1초쯤 사이에 마이크로 들어온 가장 큰 소리(0~255)
    """

    inputs: _DeviceNames = Field(default_factory=list)
    outputs: _DeviceNames = Field(default_factory=list)
    input: _DeviceName = ""
    output: _DeviceName = ""
    microphone_open: bool = False
    microphone_level: _Level = LEVEL_MIN


class AudioSelectArguments(_Message):
    """
    쓸 장치를 바꾸는 요청. 적지 않은 쪽은 그대로 둡니다.

    @param input: 바꿀 마이크 장치. 빈 글이면 운영체제의 기본 장치, None이면 그대로
    @param output: 바꿀 스피커 장치. 빈 글이면 운영체제의 기본 장치, None이면 그대로
    """

    input: _DeviceName | None = None
    output: _DeviceName | None = None


class AudioTestToneData(_Message):
    """
    시험 소리를 낸 결과.

    @param seconds: 낸 소리의 길이(초)
    """

    seconds: Annotated[float, Field(ge=0)]
