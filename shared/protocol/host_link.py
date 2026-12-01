"""
@file host_link.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드와 호스트 에이전트 사이(IF-03)의 메시지입니다.
@module shared.protocol.host_link

연결을 맺고 유지하는 메시지, 듣기 상태와 소리 크기 측정값, 화면 모드 메시지가 있습니다.
음성과 명령 메시지는 해당 구현 단계에서 종류를 더합니다.
"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.display import ScreenMode
from shared.domain.voice import (
    LEVEL_BAND_COUNT,
    LEVEL_MAX,
    LEVEL_MIN,
    LevelSource,
    ListeningState,
)

# 호스트 에이전트 → 백엔드
KIND_HOST_HELLO = "host.hello"
KIND_VOICE_LISTENING = "voice.listening"
KIND_AUDIO_LEVELS = "audio.levels"
KIND_DISPLAY_MODE = "display.mode"
# 백엔드 → 호스트 에이전트
KIND_HOST_WELCOME = "host.welcome"
KIND_DISPLAY_SET_MODE = "display.set_mode"
# 양방향
KIND_LINK_PING = "link.ping"
KIND_LINK_PONG = "link.pong"
KIND_LINK_ERROR = "link.error"

# 연결 경로. 서버와 클라이언트가 같은 값을 쓰도록 규약에 둡니다.
HOST_LINK_PATH = "/links/host"

# 자기소개에 적는 기능 이름. 백엔드는 이 기능이 있는 호스트 에이전트에만 해당 요청을 보냅니다.
# 표시 창(막과 마크 창, 프라이데이 화면 창)과 트레이를 다룰 수 있음(HST-STAT-04).
CAPABILITY_DISPLAY = "display"

_Level = Annotated[int, Field(ge=LEVEL_MIN, le=LEVEL_MAX)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HostHello(_Message):
    """
    호스트 에이전트가 연결 직후 보내는 자기소개.

    @param agent_version: 호스트 에이전트의 버전
    @param platform: 운영체제 이름(예: win32)
    @param capabilities: 이 호스트 에이전트가 수행할 수 있는 기능 이름 목록
    """

    agent_version: str
    platform: str
    capabilities: list[str] = Field(default_factory=list)


class HostWelcome(_Message):
    """
    백엔드가 자기소개를 받아들였음을 알리는 답.

    @param server_time: 백엔드의 현재 시각(UTC)
    @param heartbeat_seconds: 호스트 에이전트가 ping을 보낼 간격
    """

    server_time: datetime
    heartbeat_seconds: float


class LinkPing(_Message):
    """연결이 살아 있는지 묻는 메시지."""


class LinkPong(_Message):
    """ping에 대한 답."""


class LinkError(_Message):
    """
    규약 오류를 상대에게 알리는 메시지.

    @param code: 오류 코드
    @param detail: 사람이 읽는 설명. 비밀 값은 넣지 않습니다.
    """

    code: str
    detail: str


class VoiceListening(_Message):
    """
    호스트 에이전트의 듣기 상태가 바뀌었음을 알리는 메시지(HST-WAKE-03).

    연결한 뒤 소리 장치가 준비되면 한 번 보내고, 그 뒤로는 바뀔 때마다 보냅니다.

    @param state: 지금의 듣기 상태
    @param follow_up_seconds: 후속 대기일 때, 호출어 없이 기다리는 시간(초). 그 밖에는 None
    """

    state: ListeningState
    follow_up_seconds: Annotated[float, Field(gt=0, le=600)] | None = None


class AudioLevels(_Message):
    """
    소리 크기 측정값 하나(HST-AUD-06). 화면의 막대를 움직이는 데만 쓰고 저장하지 않습니다.

    듣는 중에는 마이크 입력을, 말하는 중에는 스피커로 내보내는 음성을 잽니다.
    호출 전의 소리는 재지도 보내지도 않습니다(NF-07).

    @param source: 잰 곳
    @param overall: 전체 크기(0~255)
    @param bands: 낮은 대역부터 높은 대역까지의 크기(0~255)
    """

    source: LevelSource
    overall: _Level
    bands: Annotated[list[_Level], Field(min_length=LEVEL_BAND_COUNT, max_length=LEVEL_BAND_COUNT)]


class DisplayMode(_Message):
    """
    화면 모드. 호스트 에이전트가 지금 모드를 알릴 때(`display.mode`)와
    백엔드가 모드를 바꾸라고 할 때(`display.set_mode`) 함께 씁니다.

    @param mode: 화면 모드
    """

    mode: ScreenMode
