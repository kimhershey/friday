"""
@file test_listening_settings_control.py
@description 듣기 설정의 처리기(UI-06)가 호출어 감도를 두 감지기의 문턱에, 이어서 듣는 시간을 음성 대화에 입히는지 확인합니다.
@module agent.tests.test_listening_settings_control
"""

from agent.voice.listening_settings_control import ListeningSettingsControl
from agent.wake.wake_phrase import WakePhrase
from shared.domain.listening import WakeMatch, WakeReadiness, WakeSensitivity
from shared.protocol.host_control import NoArguments
from shared.protocol.host_listening import ListeningSetArguments, ListeningStatusData


class _Detector:
    """받은 문턱을 적어 두는 감지기."""

    def __init__(self) -> None:
        self.thresholds: list[float] = []

    def set_threshold(self, threshold: float) -> None:
        self.thresholds.append(threshold)


class _Session:
    """이어서 듣는 시간과 호출 연습만 쥔 음성 대화."""

    def __init__(self, follow_up_seconds: float) -> None:
        self.follow_up_seconds = follow_up_seconds
        self.is_wake_trial = False
        self.adapts_speech_end = False
        self.speech_end_seconds = 0.8

    def set_follow_up_seconds(self, seconds: float) -> None:
        self.follow_up_seconds = seconds

    def set_wake_trial(self, is_on: bool) -> None:
        self.is_wake_trial = is_on

    def set_adapts_speech_end(self, is_on: bool) -> None:
        self.adapts_speech_end = is_on


def _control(
    session: _Session,
    detectors: list[_Detector],
    *,
    base: float = 0.5,
    phrase: WakePhrase | None = None,
) -> ListeningSettingsControl:
    return ListeningSettingsControl(
        session=session,
        detectors=detectors,
        base_threshold=base,
        phrase=phrase or WakePhrase(),
    )


async def test_status_starts_from_the_configured_values() -> None:
    control = _control(_Session(8.0), [_Detector()])

    status = await control.status(NoArguments())

    assert status == ListeningStatusData(
        wake_sensitivity=WakeSensitivity.NORMAL,
        follow_up_seconds=8.0,
        speech_threshold=0.5,
        wake_match=WakeMatch.STRICT,
        adapts_speech_end=False,
        speech_end_seconds=0.8,
    )


async def test_sensitivity_moves_the_threshold_of_every_detector() -> None:
    detectors = [_Detector(), _Detector()]
    control = _control(_Session(8.0), detectors)

    changed = await control.change(ListeningSetArguments(wake_sensitivity=WakeSensitivity.HIGH))

    assert changed.wake_sensitivity is WakeSensitivity.HIGH
    assert [detector.thresholds for detector in detectors] == [[0.35], [0.35]]


async def test_going_back_to_normal_restores_the_configured_threshold() -> None:
    detector = _Detector()
    control = _control(_Session(8.0), [detector], base=0.6)

    await control.change(ListeningSetArguments(wake_sensitivity=WakeSensitivity.LOW))
    await control.change(ListeningSetArguments(wake_sensitivity=WakeSensitivity.NORMAL))

    assert detector.thresholds == [0.75, 0.6]


async def test_follow_up_time_is_changed_without_touching_the_sensitivity() -> None:
    detector = _Detector()
    session = _Session(8.0)
    control = _control(session, [detector])

    changed = await control.change(ListeningSetArguments(follow_up_seconds=0))

    assert changed == ListeningStatusData(
        wake_sensitivity=WakeSensitivity.NORMAL,
        follow_up_seconds=0.0,
        speech_threshold=0.5,
        wake_match=WakeMatch.STRICT,
        adapts_speech_end=False,
        speech_end_seconds=0.8,
    )
    assert session.follow_up_seconds == 0
    assert detector.thresholds == []


class _OtherSounds:
    """켜고 끈 것만 적어 두는, 다른 소리를 낮추는 처리기."""

    def __init__(self, *, is_enabled: bool) -> None:
        self.is_enabled = is_enabled

    def set_enabled(self, is_enabled: bool) -> None:
        self.is_enabled = is_enabled


async def test_lowering_other_sounds_is_reported_and_changed() -> None:
    other_sounds = _OtherSounds(is_enabled=True)
    control = ListeningSettingsControl(
        session=_Session(8.0),
        detectors=[],
        base_threshold=0.5,
        phrase=WakePhrase(),
        other_sounds=other_sounds,
    )

    assert (await control.status(NoArguments())).lowers_other_sounds is True

    changed = await control.change(ListeningSetArguments(lowers_other_sounds=False))

    assert changed.lowers_other_sounds is False
    assert other_sounds.is_enabled is False


async def test_a_pc_that_cannot_lower_other_sounds_lets_the_choice_pass() -> None:
    control = _control(_Session(8.0), [_Detector()])

    changed = await control.change(ListeningSetArguments(lowers_other_sounds=True))

    # 다룰 수 없다고 알리고, 다른 설정은 그대로 둡니다.
    assert changed.lowers_other_sounds is None
    assert changed.follow_up_seconds == 8.0


async def test_threshold_can_be_chosen_as_a_number() -> None:
    detectors = [_Detector(), _Detector()]
    control = _control(_Session(8.0), detectors)

    changed = await control.change(ListeningSetArguments(speech_threshold=0.42))

    assert [detector.thresholds for detector in detectors] == [[0.42], [0.42]]
    assert changed.speech_threshold == 0.42
    # 세 단계 가운데 어느 것과도 같지 않으면 감도는 비워 둡니다.
    assert changed.wake_sensitivity is None


async def test_number_that_equals_a_preset_reports_that_preset() -> None:
    control = _control(_Session(8.0), [_Detector()])

    changed = await control.change(ListeningSetArguments(speech_threshold=0.35))

    assert changed.wake_sensitivity is WakeSensitivity.HIGH


async def test_number_wins_over_a_preset_sent_together() -> None:
    detector = _Detector()
    control = _control(_Session(8.0), [detector])

    await control.change(
        ListeningSetArguments(wake_sensitivity=WakeSensitivity.LOW, speech_threshold=0.3)
    )

    assert detector.thresholds == [0.3]


async def test_wake_match_is_applied_to_the_wake_phrase() -> None:
    phrase = WakePhrase()
    control = _control(_Session(8.0), [_Detector()], phrase=phrase)
    assert not phrase.opens("브라이데이")

    changed = await control.change(ListeningSetArguments(wake_match=WakeMatch.NORMAL))

    assert changed.wake_match is WakeMatch.NORMAL
    assert phrase.opens("브라이데이")


async def test_configured_wake_match_is_applied_at_start() -> None:
    phrase = WakePhrase()

    ListeningSettingsControl(
        session=_Session(8.0),
        detectors=[],
        base_threshold=0.5,
        phrase=phrase,
        wake_match=WakeMatch.LENIENT,
    )

    assert phrase.min_similarity == 0.8


async def test_wake_trial_is_switched_and_reported() -> None:
    # 첫 설정을 마치기 전에는 백엔드가 호출 연습을 켜고, 마치면 끕니다.
    session = _Session(8.0)
    control = _control(session, [_Detector()])

    turned_on = await control.change(ListeningSetArguments(wake_trial=True))
    was_on = session.is_wake_trial
    turned_off = await control.change(ListeningSetArguments(wake_trial=False))

    assert (was_on, turned_on.wake_trial) == (True, True)
    assert (session.is_wake_trial, turned_off.wake_trial) == (False, False)


async def test_adapting_the_end_of_speech_is_switched_and_reported() -> None:
    session = _Session(8.0)
    control = _control(session, [_Detector()])

    turned_on = await control.change(ListeningSetArguments(adapts_speech_end=True))
    untouched = await control.change(ListeningSetArguments(follow_up_seconds=4.0))
    turned_off = await control.change(ListeningSetArguments(adapts_speech_end=False))

    assert turned_on.adapts_speech_end is True
    assert untouched.adapts_speech_end is True
    assert (session.adapts_speech_end, turned_off.adapts_speech_end) == (False, False)


async def test_other_changes_leave_the_wake_trial_alone() -> None:
    session = _Session(8.0)
    session.set_wake_trial(True)
    control = _control(session, [_Detector()])

    await control.change(ListeningSetArguments(follow_up_seconds=4.0))

    assert session.is_wake_trial is True


class _WakeWord:
    """준비가 됐는지만 쥔 호출어 감지기."""

    def __init__(self, readiness: WakeReadiness) -> None:
        self.readiness = readiness


async def test_wake_readiness_is_reported_as_the_detector_says() -> None:
    wake_word = _WakeWord(WakeReadiness.PREPARING)
    control = ListeningSettingsControl(
        session=_Session(8.0),
        detectors=[],
        base_threshold=0.5,
        phrase=WakePhrase(),
        wake_word=wake_word,
    )

    # 호출어 모델을 내려받는 동안에는 준비 중이라고 알립니다.
    assert (await control.status(NoArguments())).wake_readiness is WakeReadiness.PREPARING

    # 다 읽으면 바로 준비됐다고 알립니다. 설정을 바꾼 답에도 같은 값이 실립니다.
    wake_word.readiness = WakeReadiness.READY
    changed = await control.change(ListeningSetArguments(follow_up_seconds=5.0))
    assert changed.wake_readiness is WakeReadiness.READY


async def test_wake_readiness_is_ready_without_a_detector() -> None:
    control = _control(_Session(8.0), [])

    assert (await control.status(NoArguments())).wake_readiness is WakeReadiness.READY
