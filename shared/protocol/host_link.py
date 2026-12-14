"""
@file host_link.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드와 호스트 에이전트 사이(IF-03)의 메시지입니다.
@module shared.protocol.host_link

연결을 맺고 유지하는 메시지, 듣기 상태와 소리 크기 측정값, 화면 모드 메시지,
사용자의 말을 넘기고 프라이데이의 음성을 재생시키는 메시지가 있습니다.
PC 제어와 조회를 시키는 명령 메시지는 `shared.protocol.host_control`에 있습니다.

소리는 16비트 정수, 한 채널의 PCM을 base64로 적어 보냅니다. 메시지 하나의 소리는
`AUDIO_CHUNK_MAX_BYTES`를 넘지 않게 나눕니다.
"""

import base64
from datetime import datetime
from typing import Annotated

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field

from shared.domain.display import ScreenMode, SecondaryView
from shared.domain.voice import (
    AUDIO_CHUNK_MAX_BYTES,
    LEVEL_BAND_COUNT,
    LEVEL_MAX,
    LEVEL_MIN,
    SAMPLE_RATE_MAX,
    SAMPLE_RATE_MIN,
    LevelSource,
    ListeningState,
    SpeechEndReason,
    UtteranceOutcome,
    VoiceState,
)

# 호스트 에이전트 → 백엔드
KIND_HOST_HELLO = "host.hello"
KIND_VOICE_LISTENING = "voice.listening"
KIND_AUDIO_LEVELS = "audio.levels"
KIND_DISPLAY_MODE = "display.mode"
KIND_UTTERANCE_START = "voice.utterance.start"
KIND_UTTERANCE_AUDIO = "voice.utterance.audio"
KIND_UTTERANCE_END = "voice.utterance.end"
KIND_UTTERANCE_CANCEL = "voice.utterance.cancel"
KIND_SPEECH_SEGMENT_STARTED = "speech.segment.started"
KIND_SPEECH_FINISHED = "speech.finished"
KIND_VOICE_STOP = "voice.stop"
# 백엔드 → 호스트 에이전트
KIND_HOST_WELCOME = "host.welcome"
KIND_DISPLAY_SET_MODE = "display.set_mode"
KIND_UTTERANCE_RESULT = "voice.utterance.result"
KIND_SPEECH_AUDIO = "speech.audio"
KIND_SPEECH_END = "speech.end"
KIND_SPEECH_STOP = "speech.stop"
KIND_VOICE_STATE = "voice.state"
# 양방향
KIND_LINK_PING = "link.ping"
KIND_LINK_PONG = "link.pong"
KIND_LINK_ERROR = "link.error"

# 연결 경로. 서버와 클라이언트가 같은 값을 쓰도록 규약에 둡니다.
HOST_LINK_PATH = "/links/host"

# 자기소개에 적는 기능 이름. 백엔드는 이 기능이 있는 호스트 에이전트에만 해당 요청을 보냅니다.
# 표시 창(막과 마크 창, 프라이데이 화면 창)과 트레이를 다룰 수 있음(HST-STAT-04).
CAPABILITY_DISPLAY = "display"
# 프라이데이의 상태를 트레이 아이콘으로 보일 수 있음(HST-STAT-01). 백엔드가 음성 상태를 알려 줍니다.
CAPABILITY_STATUS = "status"

# 자기소개에 적는 운영체제 판 번호의 최대 길이(글자). 보내는 쪽이 이 길이로 자릅니다.
OS_VERSION_MAX_CHARACTERS = 64

_Level = Annotated[int, Field(ge=LEVEL_MIN, le=LEVEL_MAX)]
_Identifier = Annotated[str, Field(min_length=1, max_length=64)]
_SampleRate = Annotated[int, Field(ge=SAMPLE_RATE_MIN, le=SAMPLE_RATE_MAX)]
# 소리 한 조각. 메시지에는 base64 글로 실리고, 읽으면 바이트로 풀립니다.
_Audio = Annotated[Base64Bytes, Field(min_length=1, max_length=AUDIO_CHUNK_MAX_BYTES)]
_SegmentIndex = Annotated[int, Field(ge=0)]


def pack_audio(audio: bytes) -> bytes:
    """
    소리 조각을 메시지에 넣을 모양(base64)으로 바꿉니다.

    @param audio: PCM 바이트. `AUDIO_CHUNK_MAX_BYTES` 이하여야 합니다.
    @returns: 메시지의 소리 칸에 넣을 값
    """
    return base64.b64encode(audio)


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HostHello(_Message):
    """
    호스트 에이전트가 연결 직후 보내는 자기소개.

    @param agent_version: 호스트 에이전트의 버전
    @param platform: 운영체제 이름(예: win32)
    @param os_version: 운영체제의 판 번호(예: 10.0.22631). 알리지 않는 옛 에이전트는 빈 글
    @param capabilities: 이 호스트 에이전트가 수행할 수 있는 기능 이름 목록
    """

    agent_version: str
    platform: str
    os_version: Annotated[str, Field(max_length=OS_VERSION_MAX_CHARACTERS)] = ""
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
    @param wake_ready: 호출어를 가릴 준비가 됐는지. 처음 켰을 때 호출어 모델을 내려받고 읽는 동안은
        False이고, 준비가 되면 다시 보냅니다. 알리지 않는 옛 에이전트는 준비된 것으로 봅니다.
    """

    state: ListeningState
    follow_up_seconds: Annotated[float, Field(gt=0, le=600)] | None = None
    wake_ready: bool = True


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
    @param secondary: 보조 모니터에 띄울 것(UI-11). 백엔드가 알릴 때만 싣고, 호스트 에이전트가 모드를 알릴 때는 비웁니다.
    @param is_automatic: 사용자가 시킨 것이 아니라 백엔드가 스스로 바꾸는 모드인지(눈으로 봐야 할 내용이
        생겼을 때, UI-12). 화면을 독점하는 프로그램이 앞에 있고 그 위에 띄우지 않기로 했으면 호스트
        에이전트는 따르지 않고 지금의 모드를 다시 알립니다.
    """

    mode: ScreenMode
    secondary: SecondaryView | None = None
    is_automatic: bool = False


class UtteranceStart(_Message):
    """
    사용자의 말을 넘기기 시작한다는 메시지. 호출어 뒤의 말이나 후속 대기 중의 말에 보냅니다.

    말하는 중이나 생각하는 중에 이 메시지가 오면 백엔드는 하던 답을 그만둡니다(VO-05).

    @param utterance_id: 이 말의 식별 값
    @param sample_rate: 이어서 보낼 소리의 표본 주파수(Hz)
    """

    utterance_id: _Identifier
    sample_rate: _SampleRate


class UtteranceAudio(_Message):
    """
    말의 소리 한 조각. 말하는 도중에 차례대로 보냅니다.

    @param utterance_id: 말의 식별 값
    @param audio: 반향을 없앤 뒤의 마이크 소리
    """

    utterance_id: _Identifier
    audio: _Audio


class UtteranceEnd(_Message):
    """말이 끝났다는 메시지(VO-03). 백엔드는 이때부터 답을 만듭니다."""

    utterance_id: _Identifier


class UtteranceCancel(_Message):
    """넘기던 말을 버리라는 메시지. 호출된 뒤 아무 말도 없을 때 보냅니다."""

    utterance_id: _Identifier


class UtteranceResult(_Message):
    """
    백엔드가 말을 어떻게 다뤘는지 알리는 답.

    받아들였으면 곧 `speech.audio`가 이어지고, 무시했으면 호스트 에이전트는 기다리던 상태로 돌아갑니다.

    @param utterance_id: 말의 식별 값
    @param outcome: 다룬 결과
    """

    utterance_id: _Identifier
    outcome: UtteranceOutcome


class SpeechAudio(_Message):
    """
    프라이데이의 음성 한 조각. 호스트 에이전트는 받은 순서대로 이어서 재생합니다.

    문장 하나가 조각 하나(segment)이고, 긴 문장은 같은 조각 번호로 여러 번 나눠 옵니다.

    @param speech_id: 말하기 하나의 식별 값
    @param segment: 문장의 번호. 번호가 건너뛸 수 있습니다(소리 내지 않는 문장).
    @param sample_rate: 소리의 표본 주파수(Hz)
    @param audio: 소리
    @param is_segment_end: 이 문장의 마지막 조각인지
    """

    speech_id: _Identifier
    segment: _SegmentIndex
    sample_rate: _SampleRate
    audio: _Audio
    is_segment_end: bool


class SpeechEnd(_Message):
    """
    이 말하기에 더 보낼 음성이 없다는 메시지. 호스트 에이전트는 받은 것을 다 재생한 뒤 `speech.finished`를 보냅니다.

    @param speech_id: 말하기의 식별 값
    @param has_failed: 음성을 만들지 못해 도중에 그쳤는지. 그렇다면 안내음을 냅니다(VR-18).
    @param follow_up_seconds: 끝까지 들려준 뒤 호출어 없이 대답을 기다릴 시간(초). 승인을 묻는 말처럼
        대답을 기다리는 말에 넣습니다. 없으면 호스트 에이전트의 설정 값을 씁니다.
    """

    speech_id: _Identifier
    has_failed: bool = False
    follow_up_seconds: Annotated[float, Field(ge=0, le=600)] | None = None


class SpeechStop(_Message):
    """
    재생을 바로 멈추라는 메시지(정지 단추, 멈춤 명령).

    @param speech_id: 멈출 말하기의 식별 값
    """

    speech_id: _Identifier


class SpeechSegmentStarted(_Message):
    """
    문장 하나의 소리를 내기 시작했다는 알림. 백엔드는 이것으로 실제로 말한 데까지를 압니다(VR-19).

    @param speech_id: 말하기의 식별 값
    @param segment: 문장의 번호
    """

    speech_id: _Identifier
    segment: _SegmentIndex


class SpeechFinished(_Message):
    """
    재생이 끝났거나 멈췄다는 알림.

    @param speech_id: 말하기의 식별 값
    @param reason: 끝난 까닭. 호스트 에이전트는 completed, barge_in, stopped만 보냅니다.
    """

    speech_id: _Identifier
    reason: SpeechEndReason


class VoiceStateNotice(_Message):
    """
    화면에 알리는 음성 상태가 바뀌었음을 호스트 에이전트에 알리는 메시지(HST-STAT-01).

    호스트 에이전트는 듣기 상태만 알고, 생각하는 중이나 수행 중은 백엔드만 압니다. 트레이 아이콘이
    화면의 마크와 같은 상태를 보이도록, 붙었을 때 한 번 보내고 그 뒤로는 바뀔 때마다 보냅니다.

    @param state: 지금의 음성 상태
    """

    state: VoiceState


class VoiceStop(_Message):
    """
    호스트 에이전트에서 긴급 정지를 눌렀다는 알림(HST-STAT-03, NF-11).

    호스트 에이전트는 듣던 말과 내던 소리를 이미 멈췄습니다. 백엔드는 하던 답을 멈춥니다.
    """
