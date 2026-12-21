"""
@file listening_state.py
@description 호출과 듣기(HST-WAKE-03) — 듣기 상태(대기, 듣는 중, 후속 대기, 음소거)를 정하고 할 일을 알려 줍니다.
@module agent.wake.listening_state

장치도 연결도 모르는 계산입니다. 마이크의 토막과 감지 결과, 재생의 시작과 끝을 받아
상태를 바꾸고, 그 결과로 해야 할 일(말 넘기기, 상태 알리기, 재생 멈추기)을 차례대로 돌려줍니다.
시간은 받은 소리의 길이로 셉니다.

- 대기: 호출어를 기다립니다. 호출어 전의 소리는 어디에도 남기지 않습니다(NF-07).
- 듣는 중: 말을 넘깁니다. 말이 끝나면 끝을 알리고 대기로 돌아갑니다(VO-03).
- 후속 대기: 답을 다 들려준 뒤 한동안은 호출어 없이 말소리만으로 듣기 시작합니다(VO-06).
- 재생 중: 호출어나 말소리가 들리면 재생을 멈추고 듣기 시작합니다(끼어들기, VO-05).
- 음소거: 마이크의 소리를 처리하지 않습니다(VO-08).

말이 끝났다고 보는 조용함의 길이는 켜 두면 사용자의 말버릇에 맞춰 옮깁니다(`SpeechEndTuner`).
말을 넘긴 직후에 사용자가 곧 다시 말하면 끊긴 것으로 보고 길이를 늘립니다.
"""

import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace

from agent.wake.ports import WakeHit
from agent.wake.speech_end_tuner import SpeechEndTuner
from agent.wake.speech_gate import GateChange, SpeechGate
from shared.domain.voice import ListeningState


@dataclass(frozen=True)
class ListeningRules:
    """
    듣기 상태를 정하는 시간 값(초)과 선택.

    @param follow_up_seconds: 후속 대기의 길이. 0이면 후속 대기를 하지 않습니다.
    @param speech_start_seconds: 말소리가 이만큼 이어지면 말이 시작된 것으로 봅니다.
    @param speech_end_seconds: 조용함이 이만큼 이어지면 말이 끝난 것으로 봅니다.
    @param no_speech_seconds: 호출된 뒤 이만큼 말이 없으면 듣기를 그만둡니다.
    @param max_utterance_seconds: 말 하나의 가장 긴 길이. 넘으면 거기서 끝난 것으로 봅니다.
    @param pre_roll_seconds: 말소리로 듣기 시작할 때, 시작을 알아챈 때보다 이만큼 앞의 소리부터 넘깁니다.
    @param barge_in_on_speech: 재생 중에 호출어가 아닌 말소리로도 끼어들 수 있는지
    @param wake_trial_hold_seconds: 호출 연습 중에 호출어를 들었을 때 듣는 모습을 보이는 시간.
        응답음이 끝날 만큼 보인 뒤 대기로 돌아갑니다.
    @param adapts_speech_end: 말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮길지. 끄면 늘 speech_end_seconds입니다.
    @param speech_end_max_seconds: 옮긴 길이의 한도. speech_end_seconds보다 짧으면 옮기지 않습니다.
    """

    follow_up_seconds: float
    speech_start_seconds: float
    speech_end_seconds: float
    no_speech_seconds: float
    max_utterance_seconds: float
    pre_roll_seconds: float
    barge_in_on_speech: bool
    wake_trial_hold_seconds: float = 1.0
    adapts_speech_end: bool = False
    speech_end_max_seconds: float = 0.0


@dataclass(frozen=True)
class ReportState:
    """듣기 상태를 백엔드에 알립니다(`voice.listening`)."""

    state: ListeningState
    follow_up_seconds: float | None = None


@dataclass(frozen=True)
class BeginUtterance:
    """말을 넘기기 시작합니다(`voice.utterance.start`)."""

    utterance_id: str


@dataclass(frozen=True)
class SendAudio:
    """말의 소리 한 토막을 넘깁니다(`voice.utterance.audio`)."""

    utterance_id: str
    audio: bytes


@dataclass(frozen=True)
class EndUtterance:
    """말이 끝났음을 알립니다(`voice.utterance.end`)."""

    utterance_id: str


@dataclass(frozen=True)
class CancelUtterance:
    """넘기던 말을 버리게 합니다(`voice.utterance.cancel`)."""

    utterance_id: str


@dataclass(frozen=True)
class StopPlayback:
    """끼어들었으니 재생을 멈추고 그 사실을 알립니다(`speech.finished`의 barge_in)."""


@dataclass(frozen=True)
class AcknowledgeWake:
    """호출만 했으니 듣고 있다는 응답음을 냅니다(VR-03). 명령을 이어 말했으면 내지 않습니다."""


type Effect = (
    ReportState
    | BeginUtterance
    | SendAudio
    | EndUtterance
    | CancelUtterance
    | StopPlayback
    | AcknowledgeWake
)


@dataclass
class _Utterance:
    """넘기고 있는 말 하나."""

    utterance_id: str
    # 넘긴 소리의 길이(초).
    elapsed_seconds: float
    # 말소리가 한 번이라도 시작됐는지. 호출어만 부르고 아직 말하지 않았으면 False.
    has_speech: bool
    # 호출어 감지기가 들고 있다가 먼저 넘긴 소리의 길이(초). 말이 없는 시간을 셀 때는 뺍니다.
    lead_seconds: float = 0.0


def _new_utterance_id() -> str:
    return uuid.uuid4().hex


class ListeningMachine:
    """듣기 상태 기계."""

    def __init__(
        self, rules: ListeningRules, *, new_id: Callable[[], str] = _new_utterance_id
    ) -> None:
        """
        @param rules: 시간 값과 선택
        @param new_id: 말의 식별 값을 만드는 함수
        """
        self._rules = rules
        self._new_id = new_id
        self._state = ListeningState.STANDBY
        # 말 끝으로 보는 조용함의 길이. 켜 두면 말버릇에 맞춰 옮깁니다.
        self._tuner = SpeechEndTuner(
            base_seconds=rules.speech_end_seconds,
            max_seconds=rules.speech_end_max_seconds,
            is_enabled=rules.adapts_speech_end,
        )
        self._gate = SpeechGate(
            start_seconds=rules.speech_start_seconds, end_seconds=self._tuner.seconds
        )
        # 말을 넘긴 직후, 끊긴 말인지 살피는 중이면 앞말의 끝에서 지금까지의 길이(초). 아니면 None.
        self._since_speech_end_seconds: float | None = None
        self._utterance: _Utterance | None = None
        self._is_playing = False
        self._follow_up_left_seconds = 0.0
        # 호출 연습(첫 설정 화면): 호출어를 들으면 응답음만 내고 말은 넘기지 않습니다.
        self._is_wake_trial = False
        # 호출 연습 중에 듣는 모습을 더 보일 시간(초). 0이면 보이는 중이 아닙니다.
        self._trial_hold_left_seconds = 0.0
        # 말소리로 듣기 시작할 수 있을 때만 채우는 직전 소리(토막, 길이).
        self._pre_roll: deque[tuple[bytes, float]] = deque()
        self._pre_roll_seconds = 0.0

    @property
    def state(self) -> ListeningState:
        """지금의 듣기 상태."""
        return self._state

    @property
    def is_capturing(self) -> bool:
        """말을 넘기는 중인지. 이때만 마이크의 소리 크기를 잽니다."""
        return self._state is ListeningState.LISTENING

    @property
    def is_wake_trial(self) -> bool:
        """호출 연습 중인지. 첫 설정을 마치기 전에 켜집니다."""
        return self._is_wake_trial

    def set_wake_trial(self, is_on: bool) -> None:
        """
        호출 연습을 켜거나 끕니다. 켜면 호출어를 들어도 응답음만 내고 대기로 돌아갑니다.

        듣고 있던 말과 듣는 모습을 보이던 시간은 그대로 끝까지 둡니다. 백엔드와의 연결이 끊기면 꺼집니다.

        @param is_on: 켜면 True
        """
        self._is_wake_trial = is_on

    @property
    def follow_up_seconds(self) -> float:
        """대답한 뒤 호출어 없이 이어서 듣는 시간(초). 0이면 이어서 듣지 않습니다."""
        return self._rules.follow_up_seconds

    def set_follow_up_seconds(self, seconds: float) -> None:
        """
        이어서 듣는 시간을 바꿉니다(UI-06). 다음 대답부터 따르고, 지금 하고 있는 후속 대기는 그대로 둡니다.

        @param seconds: 새 시간(초). 0이면 이어서 듣지 않습니다.
        """
        self._rules = replace(self._rules, follow_up_seconds=max(seconds, 0.0))

    @property
    def adapts_speech_end(self) -> bool:
        """말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮기는 중인지."""
        return self._tuner.is_enabled

    @property
    def speech_end_seconds(self) -> float:
        """지금 말 끝으로 보는 조용함의 길이(초)."""
        return self._tuner.seconds

    def set_adapts_speech_end(self, is_on: bool) -> None:
        """
        말 끝으로 보는 조용함의 길이를 말버릇에 맞춰 옮길지를 바꿉니다. 끄면 정해 둔 길이로 돌아갑니다.

        @param is_on: 켜면 True
        """
        self._tuner.set_enabled(is_on)
        self._since_speech_end_seconds = None
        self._gate.set_end_seconds(self._tuner.seconds)

    def report(self) -> ReportState:
        """
        지금 상태를 알리는 일을 만듭니다. 백엔드에 연결했을 때 한 번 보냅니다.

        @returns: 지금 상태. 후속 대기면 남은 시간도 담습니다.
        """
        if self._state is ListeningState.FOLLOW_UP:
            return ReportState(self._state, self._follow_up_left_seconds)
        return ReportState(self._state)

    def hear(
        self, frame: bytes, seconds: float, *, wake: WakeHit | None, is_speech: bool
    ) -> list[Effect]:
        """
        마이크의 토막 하나를 받습니다.

        @param frame: PCM 토막
        @param seconds: 토막의 길이(초)
        @param wake: 이 토막에서 호출어를 들었으면 감지기가 알려 준 것, 아니면 None
        @param is_speech: 이 토막이 말소리인지
        @returns: 해야 할 일(차례대로)
        """
        if self._state is ListeningState.MUTED:
            return []
        change = self._gate.update(is_speech, seconds)
        passed_pause_seconds = self._gate.take_passed_pause()
        if self._utterance is not None:
            self._learn_from_pause(passed_pause_seconds)
            return self._hear_utterance(self._utterance, frame, seconds, change)
        self._watch_for_resumed_speech(seconds, change)
        if self._trial_hold_left_seconds > 0:
            return self._hear_trial_hold(seconds)

        # 1) 말소리만으로 시작할 수 있는 때에만 직전 소리를 잠깐 들고 있습니다.
        can_start_on_speech = self._can_start_on_speech()
        if can_start_on_speech:
            self._keep_pre_roll(frame, seconds)
        else:
            self._drop_pre_roll()

        # 2) 호출어: 감지기가 들고 있던 소리가 있으면 그것부터, 없으면 다음 소리부터 넘깁니다.
        if wake is not None:
            return self._begin_on_wake(wake)

        # 3) 후속 대기나 재생 중의 말소리: 말의 첫머리가 잘리지 않게 직전 소리부터 넘깁니다.
        if can_start_on_speech and change is GateChange.OPENED:
            return self._begin_on_speech()

        # 4) 후속 대기가 끝나면 대기로 돌아갑니다.
        if self._state is ListeningState.FOLLOW_UP:
            self._follow_up_left_seconds -= seconds
            if self._follow_up_left_seconds <= 0:
                self._state = ListeningState.STANDBY
                self._drop_pre_roll()
                return [ReportState(ListeningState.STANDBY)]
        return []

    def playback_began(self) -> list[Effect]:
        """
        프라이데이의 음성을 내기 시작했음을 받습니다.

        @returns: 해야 할 일. 후속 대기 중이었으면 대기로 돌아갑니다.
        """
        if self._is_playing:
            return []
        self._is_playing = True
        self._restart_speech_watch()
        if self._state is ListeningState.FOLLOW_UP:
            self._state = ListeningState.STANDBY
            return [ReportState(ListeningState.STANDBY)]
        return []

    def playback_ended(
        self, *, is_completed: bool, follow_up_seconds: float | None = None
    ) -> list[Effect]:
        """
        음성 재생이 끝났음을 받습니다.

        @param is_completed: 끝까지 들려줬는지. 멈췄거나 음성을 만들지 못해 그친 것이면 False
        @param follow_up_seconds: 이 말 뒤에만 쓸 후속 대기의 길이. 백엔드가 대답을 기다리는 말
            (승인을 묻는 말)에 정해 줍니다. 없으면 설정 값을 씁니다.
        @returns: 해야 할 일. 끝까지 들려줬으면 후속 대기로 들어갑니다(VO-06).
        """
        self._is_playing = False
        seconds = self._rules.follow_up_seconds if follow_up_seconds is None else follow_up_seconds
        is_standby = self._state is ListeningState.STANDBY
        # 호출 연습 중에는 대답을 하지 않으므로 이어서 듣지도 않습니다.
        can_follow_up = is_completed and is_standby and seconds > 0 and not self._is_wake_trial
        if not can_follow_up:
            return []
        self._state = ListeningState.FOLLOW_UP
        self._follow_up_left_seconds = seconds
        self._restart_speech_watch()
        return [ReportState(ListeningState.FOLLOW_UP, seconds)]

    def set_muted(self, is_muted: bool) -> list[Effect]:
        """
        음소거를 켜거나 끕니다(VO-08).

        @param is_muted: 켜면 True
        @returns: 해야 할 일. 듣던 말은 버립니다.
        """
        if is_muted == (self._state is ListeningState.MUTED):
            return []
        effects: list[Effect] = []
        if self._utterance is not None:
            effects.append(CancelUtterance(self._utterance.utterance_id))
            self._utterance = None
        self._trial_hold_left_seconds = 0.0
        self._restart_speech_watch()
        self._state = ListeningState.MUTED if is_muted else ListeningState.STANDBY
        effects.append(ReportState(self._state))
        return effects

    def call(self) -> list[Effect]:
        """
        호출어 대신 눌러서 부릅니다(단축키, UI-19). 호출만 한 것과 같이 다음 소리부터 넘깁니다.

        @returns: 해야 할 일. 음소거 중이거나 이미 듣는 중이면 아무 일도 없습니다.
        """
        if self._state is ListeningState.MUTED or self._utterance is not None:
            return []
        return self._begin_on_wake(WakeHit())

    def stop(self) -> list[Effect]:
        """
        긴급 정지(HST-STAT-03): 넘기던 말을 버리고 대기로 돌아갑니다. 재생은 부르는 쪽이 멈춥니다.

        @returns: 해야 할 일. 음소거는 그대로 둡니다.
        """
        effects: list[Effect] = []
        if self._utterance is not None:
            effects.append(CancelUtterance(self._utterance.utterance_id))
            self._utterance = None
        self._is_playing = False
        self._trial_hold_left_seconds = 0.0
        self._restart_speech_watch()
        if self._state in (ListeningState.MUTED, ListeningState.STANDBY):
            return effects
        self._state = ListeningState.STANDBY
        effects.append(ReportState(ListeningState.STANDBY))
        return effects

    def reset(self) -> None:
        """백엔드와의 연결이 끊겼을 때 부릅니다. 넘기던 말과 재생을 잊고 대기로 돌아갑니다."""
        self._utterance = None
        self._is_playing = False
        # 호출 연습도 끕니다. 첫 설정 전이면 다시 붙을 때 백엔드가 다시 켭니다. 끊긴 사이에
        # 첫 설정을 마쳤으면 끄라는 말을 받지 못했어도 평소처럼 듣습니다.
        self._is_wake_trial = False
        self._trial_hold_left_seconds = 0.0
        self._restart_speech_watch()
        if self._state is not ListeningState.MUTED:
            self._state = ListeningState.STANDBY

    def _can_start_on_speech(self) -> bool:
        """호출어 없이 말소리만으로 듣기 시작할 수 있는 때인지."""
        # 호출 연습 중에는 말을 넘기지 않습니다.
        if self._is_wake_trial:
            return False
        if self._state is ListeningState.FOLLOW_UP:
            return True
        return self._is_playing and self._rules.barge_in_on_speech

    def _begin(self, *, has_speech: bool) -> tuple[_Utterance, list[Effect]]:
        """말을 넘기기 시작합니다. 재생 중이었으면 먼저 멈춥니다."""
        effects: list[Effect] = []
        if self._is_playing:
            self._is_playing = False
            effects.append(StopPlayback())

        utterance = _Utterance(self._new_id(), elapsed_seconds=0.0, has_speech=has_speech)
        self._utterance = utterance
        self._since_speech_end_seconds = None
        self._state = ListeningState.LISTENING
        effects.append(ReportState(ListeningState.LISTENING))
        effects.append(BeginUtterance(utterance.utterance_id))
        return utterance, effects

    def _begin_on_speech(self) -> list[Effect]:
        """호출어 없이 말소리로 시작합니다. 들고 있던 직전 소리부터 넘깁니다."""
        utterance, effects = self._begin(has_speech=True)
        for audio, seconds in self._pre_roll:
            utterance.elapsed_seconds += seconds
            effects.append(SendAudio(utterance.utterance_id, audio))
        self._drop_pre_roll()
        return effects

    def _begin_on_wake(self, wake: WakeHit) -> list[Effect]:
        """호출어로 시작합니다. 호출만 했는지, 명령을 한 숨에 이어 말했는지에 따라 달리 셉니다."""
        if self._is_wake_trial:
            return self._acknowledge_trial()

        # 말이 아직 이어지는 중인지는 문을 되돌리기 전에 봐 둡니다.
        is_still_speaking = self._gate.is_open
        utterance, effects = self._begin(has_speech=wake.has_more_speech)
        self._drop_pre_roll()

        # 1) 감지기가 들고 있던 소리(호출어가 든 말의 처음부터)를 먼저 넘깁니다.
        if wake.audio:
            utterance.elapsed_seconds += wake.seconds
            utterance.lead_seconds = wake.seconds
            effects.append(SendAudio(utterance.utterance_id, wake.audio))

        # 2) 호출만 했으면 응답음을 내고, 그 뒤에 시작되는 말부터 셉니다. 호출어는 말로 세지 않습니다.
        if not wake.has_more_speech:
            self._gate.reset()
            effects.append(AcknowledgeWake())
            return effects

        # 3) 한 숨에 한 말이 벌써 끝났으면 바로 넘깁니다. 이어지는 중이면 조용해질 때 끝납니다.
        if not is_still_speaking:
            return [*effects, *self._finish(EndUtterance(utterance.utterance_id))]
        return effects

    def _acknowledge_trial(self) -> list[Effect]:
        """호출 연습: 듣는 모습을 잠깐 보이고 응답음을 냅니다. 말은 넘기지 않습니다."""
        # 이미 보이는 중이면 한 번의 호출로 봅니다.
        if self._trial_hold_left_seconds > 0:
            return []
        self._drop_pre_roll()
        self._gate.reset()
        self._state = ListeningState.LISTENING
        self._trial_hold_left_seconds = self._rules.wake_trial_hold_seconds
        return [ReportState(ListeningState.LISTENING), AcknowledgeWake()]

    def _hear_trial_hold(self, seconds: float) -> list[Effect]:
        """호출 연습 중에 듣는 모습을 보인 시간을 세고, 다 되면 대기로 돌아갑니다."""
        self._trial_hold_left_seconds -= seconds
        if self._trial_hold_left_seconds > 0:
            return []
        self._trial_hold_left_seconds = 0.0
        self._state = ListeningState.STANDBY
        return [ReportState(ListeningState.STANDBY)]

    def _hear_utterance(
        self, utterance: _Utterance, frame: bytes, seconds: float, change: GateChange | None
    ) -> list[Effect]:
        """듣는 중의 토막 하나를 넘기고, 말이 끝났는지 봅니다."""
        utterance.elapsed_seconds += seconds
        effects: list[Effect] = [SendAudio(utterance.utterance_id, frame)]
        if change is GateChange.OPENED:
            utterance.has_speech = True

        # 1) 말하다가 조용해졌으면 끝입니다. 곧 다시 말하는지(끊긴 말인지) 잠깐 살핍니다.
        if change is GateChange.CLOSED and utterance.has_speech:
            finished = self._finish(EndUtterance(utterance.utterance_id))
            if self._tuner.is_enabled:
                self._since_speech_end_seconds = self._gate.end_seconds
            return [*effects, *finished]

        # 2) 호출만 하고 말이 없으면 버립니다.
        waited_seconds = utterance.elapsed_seconds - utterance.lead_seconds
        is_silent_too_long = (
            not utterance.has_speech and waited_seconds >= self._rules.no_speech_seconds
        )
        if is_silent_too_long:
            return [*effects, *self._finish(CancelUtterance(utterance.utterance_id))]

        # 3) 너무 길면 거기까지만 받습니다.
        if utterance.elapsed_seconds >= self._rules.max_utterance_seconds:
            return [*effects, *self._finish(EndUtterance(utterance.utterance_id))]
        return effects

    def _finish(self, last: EndUtterance | CancelUtterance) -> list[Effect]:
        """말 넘기기를 마치고 대기로 돌아갑니다. 답을 기다리는 동안의 표시는 백엔드가 맡습니다."""
        self._utterance = None
        self._state = ListeningState.STANDBY
        return [last, ReportState(ListeningState.STANDBY)]

    def _restart_speech_watch(self) -> None:
        """말의 시작을 처음부터 다시 살핍니다. 이어지던 소리로 곧바로 시작되지 않게 합니다."""
        self._gate.reset()
        self._drop_pre_roll()
        # 프라이데이의 소리나 새로 시작한 듣기를 끊긴 말로 세지 않습니다.
        self._since_speech_end_seconds = None

    def _learn_from_pause(self, pause_seconds: float) -> None:
        """말하는 중에 끊기지 않고 지나간 쉼을 말 끝의 길이에 반영합니다."""
        if pause_seconds <= 0:
            return
        self._tuner.note_pause(pause_seconds)
        self._gate.set_end_seconds(self._tuner.seconds)

    def _watch_for_resumed_speech(self, seconds: float, change: GateChange | None) -> None:
        """
        말을 넘긴 직후에 사용자가 곧 다시 말하는지 봅니다. 그랬으면 쉬고 있었을 뿐이므로 말 끝의 길이를 늘립니다.

        @param seconds: 이 토막의 길이(초)
        @param change: 이 토막에서 말이 시작됐거나 끝났으면 그 변화
        """
        if self._since_speech_end_seconds is None:
            return
        self._since_speech_end_seconds += seconds

        # 1) 다시 말하기 시작했으면, 시작을 알아채는 데 든 말소리를 뺀 길이가 쉼입니다.
        pause_seconds = self._since_speech_end_seconds - self._rules.speech_start_seconds
        if change is GateChange.OPENED:
            self._since_speech_end_seconds = None
            self._tuner.note_cut(pause_seconds)
            self._gate.set_end_seconds(self._tuner.seconds)
            return

        # 2) 한도를 넘도록 조용하면 말이 정말 끝난 것입니다.
        if pause_seconds > self._tuner.max_seconds:
            self._since_speech_end_seconds = None

    def _keep_pre_roll(self, frame: bytes, seconds: float) -> None:
        self._pre_roll.append((frame, seconds))
        self._pre_roll_seconds += seconds
        # 가장 오래된 토막을 빼도 정한 길이가 남을 때만 뺍니다. 지금 토막은 늘 남깁니다.
        while len(self._pre_roll) > 1 and (
            self._pre_roll_seconds - self._pre_roll[0][1] >= self._rules.pre_roll_seconds
        ):
            _audio, oldest_seconds = self._pre_roll.popleft()
            self._pre_roll_seconds -= oldest_seconds

    def _drop_pre_roll(self) -> None:
        self._pre_roll.clear()
        self._pre_roll_seconds = 0.0
