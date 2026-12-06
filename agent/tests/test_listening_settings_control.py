"""
@file test_listening_settings_control.py
@description 듣기 설정의 처리기(UI-06)가 호출어 감도를 두 감지기의 문턱에, 이어서 듣는 시간을 음성 대화에 입히는지 확인합니다.
@module agent.tests.test_listening_settings_control
"""

from agent.voice.listening_settings_control import ListeningSettingsControl
from shared.domain.listening import WakeSensitivity
from shared.protocol.host_control import NoArguments
from shared.protocol.host_listening import ListeningSetArguments, ListeningStatusData


class _Detector:
    """받은 문턱을 적어 두는 감지기."""

    def __init__(self) -> None:
        self.thresholds: list[float] = []

    def set_threshold(self, threshold: float) -> None:
        self.thresholds.append(threshold)


class _Session:
    """이어서 듣는 시간만 쥔 음성 대화."""

    def __init__(self, follow_up_seconds: float) -> None:
        self.follow_up_seconds = follow_up_seconds

    def set_follow_up_seconds(self, seconds: float) -> None:
        self.follow_up_seconds = seconds


def _control(
    session: _Session, detectors: list[_Detector], *, base: float = 0.5
) -> ListeningSettingsControl:
    return ListeningSettingsControl(session=session, detectors=detectors, base_threshold=base)


async def test_status_starts_from_the_configured_values() -> None:
    control = _control(_Session(8.0), [_Detector()])

    status = await control.status(NoArguments())

    assert status == ListeningStatusData(
        wake_sensitivity=WakeSensitivity.NORMAL, follow_up_seconds=8.0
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
        wake_sensitivity=WakeSensitivity.NORMAL, follow_up_seconds=0.0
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
        session=_Session(8.0), detectors=[], base_threshold=0.5, other_sounds=other_sounds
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
