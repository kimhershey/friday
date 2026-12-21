"""
@file host_listening.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 듣기 설정(호출어 감도와 말소리 문턱, 호출어 일치, 이어서 듣는 시간, 말하는 동안 다른 소리 낮추기)을 묻고 바꾸게 하는 메시지입니다(IF-03, UI-06, VR-17).
@module shared.protocol.host_listening

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
바꾼 값은 호스트 에이전트를 다시 띄우지 않고 다음 소리부터 따릅니다.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.listening import (
    FOLLOW_UP_MAX_SECONDS,
    WakeMatch,
    WakeReadiness,
    WakeSensitivity,
)

# 명령 이름.
COMMAND_LISTENING_STATUS = "listening.status"
COMMAND_LISTENING_SET = "listening.set"

FollowUpSeconds = Annotated[float, Field(ge=0, le=FOLLOW_UP_MAX_SECONDS)]
# 말 끝으로 보는 조용함의 길이(초). 환경변수(FRIDAY_AGENT_VOICE_SPEECH_END_SECONDS)의 한도와 같습니다.
SpeechEndSeconds = Annotated[float, Field(gt=0, le=10)]
# 말소리로 보는 확률의 문턱. 감도의 계산과 같은 범위입니다.
SpeechThreshold = Annotated[float, Field(ge=0.05, le=0.95)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ListeningStatusData(_Message):
    """
    듣기 설정의 지금 상태.

    @param wake_sensitivity: 호출어 감도. 문턱을 숫자로 따로 골랐으면 None
    @param follow_up_seconds: 대답한 뒤 호출어 없이 이어서 듣는 시간(초). 0이면 이어서 듣지 않습니다.
    @param lowers_other_sounds: 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮추는지(VR-17).
        이 PC에서 다른 프로그램의 음량을 다룰 수 없으면 None
    @param speech_threshold: 말소리로 보는 확률의 문턱. 낮을수록 작은 소리에도 반응합니다.
    @param wake_match: 받아 적은 글이 호출어와 얼마나 비슷해야 받아들이는지
    @param wake_trial: 호출 연습 중인지. 첫 설정을 마치기 전에는 호출어를 들어도 응답음만 냅니다.
    @param wake_readiness: 호출어를 알아들을 준비가 됐는지. 모델을 내려받거나 읽는 동안에는 준비 중입니다.
    @param adapts_speech_end: 말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮기는지.
        이 값을 모르는 옛 호스트 에이전트는 적지 않으므로 None
    @param speech_end_seconds: 지금 말 끝으로 보는 조용함의 길이(초). 모르면 None
    """

    wake_sensitivity: WakeSensitivity | None
    follow_up_seconds: FollowUpSeconds
    lowers_other_sounds: bool | None = None
    speech_threshold: SpeechThreshold
    wake_match: WakeMatch
    wake_trial: bool = False
    wake_readiness: WakeReadiness = WakeReadiness.READY
    adapts_speech_end: bool | None = None
    speech_end_seconds: SpeechEndSeconds | None = None


class ListeningSetArguments(_Message):
    """
    바꿀 듣기 설정. 적지 않은 항목은 그대로 둡니다.

    @param wake_sensitivity: 호출어 감도
    @param follow_up_seconds: 대답한 뒤 이어서 듣는 시간(초)
    @param lowers_other_sounds: 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮출지(VR-17).
        다른 프로그램의 음량을 다룰 수 없는 PC는 이 항목을 흘려보냅니다.
    @param speech_threshold: 말소리로 보는 확률의 문턱. 감도와 함께 적으면 이 값을 따릅니다.
    @param wake_match: 받아 적은 글이 호출어와 얼마나 비슷해야 받아들일지
    @param wake_trial: 호출 연습을 켤지. 켜면 호출어를 들어도 응답음만 내고 대기로 돌아갑니다.
    @param adapts_speech_end: 말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮길지
    """

    wake_sensitivity: WakeSensitivity | None = None
    follow_up_seconds: FollowUpSeconds | None = None
    lowers_other_sounds: bool | None = None
    speech_threshold: SpeechThreshold | None = None
    wake_match: WakeMatch | None = None
    wake_trial: bool | None = None
    adapts_speech_end: bool | None = None
