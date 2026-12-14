"""
@file voice_status.py
@description 음성 대화(SVC-VOICE) — 음성 상태와 화면 모드를 화면에 알리는 API의 모양입니다.
@module backend.app.schemas.voice_status

상태는 부호로만 보내고, 화면에 보일 문구는 웹이 고릅니다.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from shared.domain.display import (
    DEFAULT_SECONDARY_VIEW,
    FeatureWindow,
    ScreenMode,
    SecondaryView,
    VisualContentAction,
)
from shared.domain.voice import LevelSource, VoiceState

# 상태 스트림의 사건 이름.
EVENT_VOICE = "voice"
EVENT_DISPLAY = "display"
EVENT_LEVEL = "level"
EVENT_TURN = "turn"
EVENT_OPERATING = "operating"
EVENT_SPEECH_OUTPUT = "speech_output"
EVENT_WINDOW = "window"


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class WorkStatus(_Schema):
    """
    지금 수행하는 일. 화면이 무엇을 얼마나 오래 하고 있는지 보이는 데 씁니다(AG-02).

    @param title: 사용자에게 보이는 일의 이름("기억 찾기")
    @param started_at: 수행을 시작한 시각(UTC)
    """

    title: str
    started_at: datetime


class VoiceStatus(_Schema):
    """
    화면에 알리는 음성 상태.

    @param state: 여덟 가지 상태 가운데 하나
    @param follow_up_seconds: 후속 대기 중이면 호출어 없이 기다리는 시간(초). 그 밖에는 None
    @param work: 수행 중이면 지금 하는 일. 그 밖에는 None
    @param wake_preparing: 호스트 에이전트가 호출어 모델을 내려받고 읽는 중이라 아직 호출어를 듣지 못하는지.
        처음 켰을 때 몇 분이 걸릴 수 있어, 화면이 "호출어 준비 중"을 보입니다.
    """

    state: VoiceState
    follow_up_seconds: float | None = None
    work: WorkStatus | None = None
    wake_preparing: bool = False


class OperatingWindow(_Schema):
    """
    프라이데이가 방금 조작한 창(UI-16). 자리는 모든 모니터를 잇는 하나의 좌표계의 실제 화소입니다.

    @param name: 창을 가진 프로그램의 이름
    @param left: 왼쪽 가장자리
    @param top: 위쪽 가장자리
    @param width: 너비
    @param height: 높이
    """

    name: str
    left: int
    top: int
    width: int
    height: int


class OperatingStatus(_Schema):
    """
    조작 중인 창의 표시.

    @param window: 표시할 창. 없으면 None(표시를 지움)
    """

    window: OperatingWindow | None = None


class SpeechOutputStatus(_Schema):
    """
    음성으로 답하는 일의 상태. 음성을 만들지 못하면 화면이 그 사실을 알립니다(VR-18).

    @param is_failing: 가장 최근에 음성을 만들려다 끝내 만들지 못했는지. 다시 만들 수 있게 되면 False
    """

    is_failing: bool = False


class DisplayStatus(_Schema):
    """
    화면 표시의 상태.

    @param mode: 화면 모드
    @param secondary_view: 보조 모니터에 띄울 것(UI-11)
    """

    mode: ScreenMode
    secondary_view: SecondaryView = DEFAULT_SECONDARY_VIEW


class WindowCommand(_Schema):
    """
    주 화면에 기능 창을 열거나 닫으라는 알림(UI-17). 말이나 글로 시켰을 때 한 번 보냅니다.

    @param window: 열 기능 창. None이면 열려 있는 기능 창을 닫습니다.
    """

    window: FeatureWindow | None = None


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


class SecondaryViewBody(_Schema):
    """
    보조 모니터에 띄울 것을 바꾸는 요청(UI-11, UI-12).

    @param view: 보조 모니터에 띄울 것
    """

    view: SecondaryView


class VisualContentView(_Schema):
    """
    눈으로 봐야 할 내용이 생겼을 때 할 일(UI-12). 읽을 때와 바꿀 때 함께 씁니다.

    @param action: 할 일(최대화 모드로 바꿔 보여 줌, 모드는 두고 말로 알림)
    """

    action: VisualContentAction


class VoiceTurnPhase(StrEnum):
    """말로 시작한 턴이 지금 어디까지 왔는지."""

    # 말을 알아듣고 답을 만들기 시작했습니다.
    HEARD = "heard"
    # 답의 문장이 나오고 있습니다.
    ANSWERING = "answering"
    # 턴이 끝나 대화에 기록했습니다. 화면은 기록된 메시지를 다시 읽습니다.
    DONE = "done"


class VoiceTurnView(_Schema):
    """
    말로 시작한 턴의 지금 모습. 화면의 대화 판이 이것으로 음성 대화를 바로 보입니다(UI-01).

    @param conversation_id: 턴을 붙인 대화의 번호
    @param turn_index: 대화 안에서의 턴 번호
    @param phase: 어디까지 왔는지
    @param user_text: 알아들은 사용자의 말
    @param answer_text: 지금까지 만든 답
    """

    conversation_id: uuid.UUID
    turn_index: int
    phase: VoiceTurnPhase
    user_text: str
    answer_text: str = ""
