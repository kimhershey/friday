"""
@file voice.py
@description 음성 상태의 낱말과 규칙 — 화면에 알리는 상태, 호스트 에이전트의 듣기 상태, 소리 크기 측정값의 모양입니다.
@module shared.domain.voice

화면에 알리는 상태는 여덟 가지입니다(UI-02). 후속 대기(VO-06)는 따로 상태를 두지 않고
듣는 중에 표시를 하나 더합니다. 상태는 호스트 에이전트가 알리는 듣기 상태와, 백엔드가
아는 프라이데이의 일(생각, 말하기, 수행, 승인 대기)을 합쳐 정합니다.
"""

from enum import StrEnum

# 측정값 하나에 담는 주파수 대역의 수(100Hz~8kHz, 로그 간격).
LEVEL_BAND_COUNT = 16
# 측정값의 범위. 0은 조용함, 255는 가장 큼.
LEVEL_MIN = 0
LEVEL_MAX = 255
# 호스트 에이전트가 측정값을 보내는 간격(초). 화면은 이 간격의 몇 배 동안 값이 없으면 끊긴 것으로 봅니다.
LEVEL_INTERVAL_SECONDS = 0.033

# 연결을 오가는 소리의 모양: 16비트 정수, 한 채널, 리틀 엔디언(PCM).
PCM_SAMPLE_BYTES = 2
# 메시지 하나에 담는 소리의 최대 크기(바이트). 긴 문장은 여러 메시지로 나눠 보냅니다.
AUDIO_CHUNK_MAX_BYTES = 32_000
# 받아들이는 표본 주파수의 범위(Hz).
SAMPLE_RATE_MIN = 8_000
SAMPLE_RATE_MAX = 48_000


class VoiceState(StrEnum):
    """화면에 알리는 음성 상태(UI-02)."""

    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    WORKING = "working"
    APPROVAL = "approval"
    MUTED = "muted"
    UNAVAILABLE = "unavailable"


class ListeningState(StrEnum):
    """호스트 에이전트의 듣기 상태(HST-WAKE-03)."""

    # 호출어를 기다립니다. 호출어 전의 소리는 버립니다(NF-07).
    STANDBY = "standby"
    # 호출되어 말을 듣고 있습니다.
    LISTENING = "listening"
    # 답한 직후, 호출어 없이 이어지는 말을 기다립니다(VO-06).
    FOLLOW_UP = "follow_up"
    # 마이크 입력을 처리하지 않습니다(VO-08).
    MUTED = "muted"


class VoiceActivity(StrEnum):
    """백엔드가 아는 프라이데이의 일. 듣기 상태보다 먼저 화면에 보입니다."""

    THINKING = "thinking"
    SPEAKING = "speaking"
    WORKING = "working"
    APPROVAL = "approval"


class LevelSource(StrEnum):
    """소리 크기를 잰 곳."""

    # 반향을 없앤 뒤의 마이크 입력. 듣는 중에만 씁니다.
    MICROPHONE = "microphone"
    # 스피커로 내보내는 프라이데이의 음성. 말하는 중에만 씁니다.
    SPEAKER = "speaker"


_ACTIVITY_STATES: dict[VoiceActivity, VoiceState] = {
    VoiceActivity.THINKING: VoiceState.THINKING,
    VoiceActivity.SPEAKING: VoiceState.SPEAKING,
    VoiceActivity.WORKING: VoiceState.WORKING,
    VoiceActivity.APPROVAL: VoiceState.APPROVAL,
}

_LISTENING_STATES: dict[ListeningState, VoiceState] = {
    ListeningState.STANDBY: VoiceState.IDLE,
    ListeningState.LISTENING: VoiceState.LISTENING,
    ListeningState.FOLLOW_UP: VoiceState.LISTENING,
    ListeningState.MUTED: VoiceState.MUTED,
}

# 상태마다 막대를 움직이는 소리. 여기에 없는 상태에서는 측정값을 화면에 넘기지 않습니다(UI-09).
_LEVEL_SOURCES: dict[VoiceState, LevelSource] = {
    VoiceState.LISTENING: LevelSource.MICROPHONE,
    VoiceState.SPEAKING: LevelSource.SPEAKER,
}


def resolve_voice_state(
    *, listening: ListeningState | None, activity: VoiceActivity | None
) -> VoiceState:
    """
    듣기 상태와 프라이데이의 일을 합쳐 화면에 알릴 상태를 정합니다.

    @param listening: 호스트 에이전트가 알린 듣기 상태. 연결이 없거나 아직 알리지 않았으면 None
    @param activity: 프라이데이가 하고 있는 일. 없으면 None
    @returns: 화면에 알릴 상태
    """
    # 1) 프라이데이가 일하는 중이면 그 일을 먼저 보입니다.
    if activity is not None:
        return _ACTIVITY_STATES[activity]

    # 2) 듣기 상태를 모르면 음성을 쓸 수 없는 것으로 봅니다.
    if listening is None:
        return VoiceState.UNAVAILABLE
    return _LISTENING_STATES[listening]


def level_source_for(state: VoiceState) -> LevelSource | None:
    """
    그 상태에서 막대를 움직이는 소리를 알려 줍니다.

    @param state: 화면에 알리는 상태
    @returns: 듣는 중이면 마이크, 말하는 중이면 스피커, 그 밖에는 None
    """
    return _LEVEL_SOURCES.get(state)


class UtteranceOutcome(StrEnum):
    """백엔드가 들은 말을 어떻게 다뤘는지."""

    # 말로 받아들였습니다. 곧 음성으로 답합니다(VR-01).
    ACCEPTED = "accepted"
    # 잡음이거나 알아들은 글이 없어 입력으로 세지 않았습니다.
    IGNORED = "ignored"
    # 부르는 이름("프라이데이")만 들렸습니다. 모델에 넘기지 않고, 에이전트가 호출로 보고 이어서 듣습니다.
    CALLED = "called"


class SpeechEndReason(StrEnum):
    """말하기가 어떻게 끝났는지."""

    # 끝까지 소리 냈습니다.
    COMPLETED = "completed"
    # 말하는 중에 사용자가 말을 시작해 멈췄습니다(VO-05).
    BARGE_IN = "barge_in"
    # 정지 단추나 멈춤 명령으로 멈췄습니다.
    STOPPED = "stopped"
    # 호스트 에이전트와의 연결이 끊겼거나 재생이 끝났다는 알림이 오지 않았습니다. 백엔드만 씁니다.
    DISCONNECTED = "disconnected"
    # 음성을 만들지 못했습니다. 답은 화면에 남습니다(VR-18). 백엔드만 씁니다.
    FAILED = "failed"
