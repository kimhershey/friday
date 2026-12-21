"""
@file test_listening_state.py
@description 듣기 상태 기계(HST-WAKE-03)가 호출, 말의 끝, 후속 대기, 끼어들기, 음소거를 제대로 정하는지 확인합니다.
@module agent.tests.test_listening_state
"""

import itertools
from dataclasses import replace

from agent.wake.listening_state import (
    AcknowledgeWake,
    BeginUtterance,
    CancelUtterance,
    Effect,
    EndUtterance,
    ListeningMachine,
    ListeningRules,
    ReportState,
    SendAudio,
    StopPlayback,
)
from agent.wake.ports import WakeHit
from shared.domain.voice import ListeningState

# 토막 하나의 길이(초). 아래 시간 값은 모두 이 배수입니다.
_FRAME = 0.25
_RULES = ListeningRules(
    follow_up_seconds=2.5,  # 10토막
    speech_start_seconds=0.5,  # 2토막
    speech_end_seconds=0.75,  # 3토막
    no_speech_seconds=2.5,  # 10토막
    max_utterance_seconds=5.0,  # 20토막
    pre_roll_seconds=0.5,  # 2토막
    barge_in_on_speech=True,
)
_WAKE = b"wake"
_QUIET = b"quiet"

_LISTENING = ReportState(ListeningState.LISTENING)
_STANDBY = ReportState(ListeningState.STANDBY)
_FOLLOW_UP = ReportState(ListeningState.FOLLOW_UP, 2.5)
_CHIME = AcknowledgeWake()


def _machine(rules: ListeningRules = _RULES) -> ListeningMachine:
    counter = itertools.count(1)
    return ListeningMachine(rules, new_id=lambda: f"u{next(counter)}")


def _wake(machine: ListeningMachine) -> list[Effect]:
    return machine.hear(_WAKE, _FRAME, wake=WakeHit(), is_speech=True)


def _speech(machine: ListeningMachine, audio: bytes = b"speech") -> list[Effect]:
    return machine.hear(audio, _FRAME, wake=None, is_speech=True)


def _quiet(machine: ListeningMachine, count: int = 1) -> list[Effect]:
    effects: list[Effect] = []
    for _ in range(count):
        effects += machine.hear(_QUIET, _FRAME, wake=None, is_speech=False)
    return effects


def _follow_up(machine: ListeningMachine) -> None:
    """답을 끝까지 들려준 직후의 상태로 만듭니다."""
    machine.playback_began()
    assert machine.playback_ended(is_completed=True) == [_FOLLOW_UP]


def test_nothing_is_sent_before_the_wake_word() -> None:
    machine = _machine()

    effects = [*_speech(machine), *_speech(machine), *_speech(machine), *_quiet(machine, 4)]

    assert effects == []
    assert machine.state is ListeningState.STANDBY
    assert not machine.is_capturing


def test_wake_word_starts_listening_from_the_next_frame() -> None:
    machine = _machine()

    started = _wake(machine)
    first = _quiet(machine)

    # 호출어 토막 자체는 넘기지 않습니다.
    assert started == [_LISTENING, BeginUtterance("u1"), _CHIME]
    assert first == [SendAudio("u1", _QUIET)]
    assert machine.is_capturing


def test_utterance_ends_when_speech_goes_quiet() -> None:
    machine = _machine()
    _wake(machine)
    _quiet(machine, 2)
    _speech(machine)
    _speech(machine)

    still_listening = _quiet(machine, 2)
    ended = _quiet(machine)

    assert still_listening == [SendAudio("u1", _QUIET), SendAudio("u1", _QUIET)]
    assert ended == [SendAudio("u1", _QUIET), EndUtterance("u1"), _STANDBY]
    assert machine.state is ListeningState.STANDBY


def test_speech_right_after_the_wake_word_is_one_utterance() -> None:
    machine = _machine()
    _wake(machine)

    # 쉬지 않고 이어 말해도, 호출어 뒤의 말이 시작된 것으로 셉니다.
    _speech(machine)
    _speech(machine)
    ended = _quiet(machine, 3)

    assert ended[-2:] == [EndUtterance("u1"), _STANDBY]


def test_wake_word_alone_is_not_taken_as_speech() -> None:
    machine = _machine()
    _wake(machine)

    # 호출어의 끝자락이 한 토막 더 들리고 조용해져도 말이 끝난 것으로 보지 않습니다.
    _speech(machine)
    effects = _quiet(machine, 5)

    assert all(isinstance(effect, SendAudio) for effect in effects)
    assert machine.is_capturing


def test_utterance_is_cancelled_when_nothing_is_said() -> None:
    machine = _machine()
    _wake(machine)

    before = _quiet(machine, 9)
    cancelled = _quiet(machine)

    assert all(isinstance(effect, SendAudio) for effect in before)
    assert cancelled == [SendAudio("u1", _QUIET), CancelUtterance("u1"), _STANDBY]


def test_utterance_is_cut_at_the_longest_length() -> None:
    machine = _machine()
    _wake(machine)

    effects: list[Effect] = []
    for _ in range(20):
        effects += _speech(machine)

    assert effects[-2:] == [EndUtterance("u1"), _STANDBY]
    assert sum(isinstance(effect, SendAudio) for effect in effects) == 20


def test_wake_word_while_listening_changes_nothing() -> None:
    machine = _machine()
    _wake(machine)

    effects = _wake(machine)

    assert effects == [SendAudio("u1", _WAKE)]


def test_completed_playback_opens_follow_up() -> None:
    machine = _machine()

    began = machine.playback_began()
    ended = machine.playback_ended(is_completed=True)

    assert began == []
    assert ended == [_FOLLOW_UP]
    assert machine.state is ListeningState.FOLLOW_UP


def test_speech_in_follow_up_starts_listening_with_the_audio_just_before() -> None:
    machine = _machine()
    _follow_up(machine)
    _quiet(machine, 3)

    first = _speech(machine, b"s1")
    second = _speech(machine, b"s2")
    ended = _quiet(machine, 3)

    # 말의 첫머리(시작을 알아채기 전의 토막)부터 넘깁니다. 그보다 앞의 조용한 토막은 버립니다.
    assert first == []
    assert second == [
        _LISTENING,
        BeginUtterance("u1"),
        SendAudio("u1", b"s1"),
        SendAudio("u1", b"s2"),
    ]
    assert ended[-2:] == [EndUtterance("u1"), _STANDBY]


def test_follow_up_closes_after_its_time() -> None:
    machine = _machine()
    _follow_up(machine)

    before = _quiet(machine, 9)
    closed = _quiet(machine)
    after = [*_speech(machine), *_speech(machine), *_speech(machine)]

    assert before == []
    assert closed == [_STANDBY]
    assert after == []


def test_wake_word_in_follow_up_starts_listening() -> None:
    machine = _machine()
    _follow_up(machine)

    assert _wake(machine) == [_LISTENING, BeginUtterance("u1"), _CHIME]


def test_sound_ongoing_when_follow_up_opens_must_start_again() -> None:
    machine = _machine(replace(_RULES, barge_in_on_speech=False))
    machine.playback_began()
    # 재생이 끝나기 전부터 이어지던 소리(말소리 끼어들기를 꺼 둔 경우)입니다.
    _speech(machine)
    _speech(machine)
    machine.playback_ended(is_completed=True)

    # 후속 대기가 열린 뒤에 다시 말의 시작으로 세어져야 듣기 시작합니다.
    first = _speech(machine, b"s1")
    second = _speech(machine, b"s2")

    assert first == []
    assert second[:2] == [_LISTENING, BeginUtterance("u1")]


def test_playback_that_did_not_complete_opens_no_follow_up() -> None:
    machine = _machine()
    machine.playback_began()

    assert machine.playback_ended(is_completed=False) == []
    assert machine.state is ListeningState.STANDBY


def test_follow_up_can_be_turned_off() -> None:
    machine = _machine(replace(_RULES, follow_up_seconds=0.0))
    machine.playback_began()

    assert machine.playback_ended(is_completed=True) == []
    assert machine.state is ListeningState.STANDBY


def test_follow_up_time_can_be_changed_while_running() -> None:
    machine = _machine()

    # 설정 창에서 바꾼 시간은 다음 대답부터 따릅니다.
    machine.set_follow_up_seconds(12.0)
    machine.playback_began()

    assert machine.follow_up_seconds == 12.0
    assert machine.playback_ended(is_completed=True) == [
        ReportState(ListeningState.FOLLOW_UP, 12.0)
    ]


def test_follow_up_can_be_turned_off_while_running() -> None:
    machine = _machine()

    machine.set_follow_up_seconds(0.0)
    machine.playback_began()

    assert machine.playback_ended(is_completed=True) == []
    assert machine.state is ListeningState.STANDBY


def test_playback_can_ask_for_its_own_follow_up_time() -> None:
    machine = _machine(replace(_RULES, follow_up_seconds=0.0))
    machine.playback_began()

    # 대답을 기다리는 말(승인을 묻는 말)은 설정이 꺼져 있어도 정해 준 시간만큼 듣습니다.
    ended = machine.playback_ended(is_completed=True, follow_up_seconds=90.0)

    assert ended == [ReportState(ListeningState.FOLLOW_UP, 90.0)]
    assert machine.report() == ReportState(ListeningState.FOLLOW_UP, 90.0)


def test_follow_up_time_of_one_playback_does_not_carry_over() -> None:
    machine = _machine()
    machine.playback_began()
    machine.playback_ended(is_completed=True, follow_up_seconds=90.0)
    machine.playback_began()

    assert machine.playback_ended(is_completed=True) == [_FOLLOW_UP]


def test_new_playback_during_follow_up_returns_to_standby() -> None:
    machine = _machine()
    _follow_up(machine)

    assert machine.playback_began() == [_STANDBY]


def test_speech_during_playback_barges_in() -> None:
    machine = _machine()
    machine.playback_began()

    first = _speech(machine, b"s1")
    second = _speech(machine, b"s2")

    # 재생을 먼저 멈추고 듣기 시작합니다.
    assert first == []
    assert second == [
        StopPlayback(),
        _LISTENING,
        BeginUtterance("u1"),
        SendAudio("u1", b"s1"),
        SendAudio("u1", b"s2"),
    ]
    # 멈춘 뒤에는 재생이 끝났다는 알림이 와도 후속 대기로 가지 않습니다.
    assert machine.playback_ended(is_completed=False) == []
    assert machine.is_capturing


def test_wake_word_during_playback_barges_in() -> None:
    machine = _machine()
    machine.playback_began()

    assert _wake(machine) == [StopPlayback(), _LISTENING, BeginUtterance("u1"), _CHIME]


def test_speech_barge_in_can_be_turned_off() -> None:
    machine = _machine(replace(_RULES, barge_in_on_speech=False))
    machine.playback_began()

    by_speech = [*_speech(machine), *_speech(machine), *_speech(machine)]
    by_wake_word = _wake(machine)

    assert by_speech == []
    assert by_wake_word == [StopPlayback(), _LISTENING, BeginUtterance("u1"), _CHIME]


def test_playback_ending_while_listening_keeps_listening() -> None:
    machine = _machine()
    _wake(machine)
    machine.playback_began()

    assert machine.playback_ended(is_completed=True) == []
    assert machine.is_capturing


def test_pre_roll_keeps_only_the_latest_audio() -> None:
    machine = _machine(replace(_RULES, speech_start_seconds=1.25))
    _follow_up(machine)

    effects: list[Effect] = []
    for mark in range(1, 6):
        effects += _speech(machine, bytes([mark]))

    # 다섯 토막째에 시작을 알아채고, 직전 두 토막만 넘깁니다.
    assert effects == [
        _LISTENING,
        BeginUtterance("u1"),
        SendAudio("u1", bytes([4])),
        SendAudio("u1", bytes([5])),
    ]


def test_muting_cancels_the_utterance_and_ignores_the_microphone() -> None:
    machine = _machine()
    _wake(machine)

    muted = machine.set_muted(True)
    while_muted = [*_wake(machine), *_speech(machine), *_quiet(machine)]
    again = machine.set_muted(True)
    unmuted = machine.set_muted(False)

    assert muted == [CancelUtterance("u1"), ReportState(ListeningState.MUTED)]
    assert while_muted == []
    assert again == []
    assert unmuted == [_STANDBY]
    assert _wake(machine) == [_LISTENING, BeginUtterance("u2"), _CHIME]


def test_reset_forgets_the_utterance_and_playback() -> None:
    machine = _machine()
    machine.playback_began()
    _wake(machine)

    machine.reset()

    assert machine.state is ListeningState.STANDBY
    assert machine.report() == _STANDBY
    # 재생도 잊었으므로 말소리만으로는 시작하지 않습니다.
    assert [*_speech(machine), *_speech(machine)] == []


def test_reset_keeps_mute() -> None:
    machine = _machine()
    machine.set_muted(True)

    machine.reset()

    assert machine.report() == ReportState(ListeningState.MUTED)


def test_report_carries_the_time_left_in_follow_up() -> None:
    machine = _machine()
    _follow_up(machine)
    _quiet(machine, 4)

    assert machine.report() == ReportState(ListeningState.FOLLOW_UP, 1.5)


def _wake_with(machine: ListeningMachine, *, has_more_speech: bool) -> list[Effect]:
    """알아채는 데 시간이 걸리는 감지기가, 들고 있던 소리 1초와 함께 호출어를 알린 것으로 합니다."""
    hit = WakeHit(audio=b"held", seconds=1.0, has_more_speech=has_more_speech)
    return machine.hear(_WAKE, _FRAME, wake=hit, is_speech=has_more_speech)


def test_command_said_in_one_breath_is_sent_from_its_start() -> None:
    machine = _machine()
    # 호출어부터 쉬지 않고 말하는 중에, 감지기가 뒤늦게 호출어를 알립니다.
    _speech(machine)
    _speech(machine)

    started = _wake_with(machine, has_more_speech=True)
    more = _speech(machine, b"more")
    ended = _quiet(machine, 3)

    # 응답음 없이, 감지기가 들고 있던 소리부터 넘깁니다(VR-03).
    assert started == [_LISTENING, BeginUtterance("u1"), SendAudio("u1", b"held")]
    assert more == [SendAudio("u1", b"more")]
    assert ended[-2:] == [EndUtterance("u1"), _STANDBY]


def test_short_command_that_already_ended_is_sent_at_once() -> None:
    machine = _machine()
    # "프라이데이 불 켜"를 다 말하고 조용해진 뒤에야 감지기가 호출어를 알립니다.
    _speech(machine)
    _speech(machine)
    _quiet(machine, 3)

    hit = WakeHit(audio=b"held", seconds=1.0, has_more_speech=True)
    effects = machine.hear(_QUIET, _FRAME, wake=hit, is_speech=False)

    assert effects == [
        _LISTENING,
        BeginUtterance("u1"),
        SendAudio("u1", b"held"),
        EndUtterance("u1"),
        _STANDBY,
    ]


def test_late_wake_word_alone_waits_for_the_command() -> None:
    machine = _machine()
    _speech(machine)
    _speech(machine)

    started = _wake_with(machine, has_more_speech=False)
    # 호출어의 끝자락 뒤로 조용해져도 끝내지 않고, 그 뒤의 말을 기다립니다.
    waiting = _quiet(machine, 5)
    _speech(machine)
    _speech(machine)
    ended = _quiet(machine, 3)

    assert started == [_LISTENING, BeginUtterance("u1"), SendAudio("u1", b"held"), _CHIME]
    assert all(isinstance(effect, SendAudio) for effect in waiting)
    assert ended[-2:] == [EndUtterance("u1"), _STANDBY]


def test_held_audio_does_not_shorten_the_wait_for_speech() -> None:
    machine = _machine()
    _wake_with(machine, has_more_speech=False)

    # 들고 있던 소리 1초는 말을 기다린 시간으로 세지 않습니다. 10토막을 다 기다립니다.
    before = _quiet(machine, 9)
    cancelled = _quiet(machine)

    assert all(isinstance(effect, SendAudio) for effect in before)
    assert cancelled[-2:] == [CancelUtterance("u1"), _STANDBY]


def test_held_audio_counts_toward_the_longest_length() -> None:
    machine = _machine()
    _speech(machine)
    _speech(machine)
    _wake_with(machine, has_more_speech=True)

    # 가장 긴 길이 5초에서 들고 있던 1초를 뺀 4초(16토막)에서 끊습니다.
    effects: list[Effect] = []
    for _ in range(16):
        effects += _speech(machine)

    assert effects[-2:] == [EndUtterance("u1"), _STANDBY]
    assert sum(isinstance(effect, SendAudio) for effect in effects) == 16


def test_calling_by_key_starts_listening_like_the_wake_word() -> None:
    machine = _machine()

    started = machine.call()
    first = _quiet(machine)

    assert started == [_LISTENING, BeginUtterance("u1"), _CHIME]
    assert first == [SendAudio("u1", _QUIET)]


def test_calling_by_key_changes_nothing_while_listening_or_muted() -> None:
    machine = _machine()
    _wake(machine)
    assert machine.call() == []

    muted = _machine()
    muted.set_muted(True)
    assert muted.call() == []
    assert muted.state is ListeningState.MUTED


def test_emergency_stop_drops_the_utterance_and_returns_to_standby() -> None:
    machine = _machine()
    _wake(machine)
    _speech(machine)

    stopped = machine.stop()

    assert stopped == [CancelUtterance("u1"), _STANDBY]
    assert not machine.is_capturing
    # 다시 불러야 듣습니다.
    assert _speech(machine) == []


def test_emergency_stop_closes_follow_up_and_forgets_the_playback() -> None:
    machine = _machine()
    _follow_up(machine)

    assert machine.stop() == [_STANDBY]
    # 이어서 듣던 시간도 끝났으므로 말소리만으로는 시작하지 않습니다.
    assert _speech(machine) == []

    # 재생 중이었다면 재생도 잊습니다. 뒤늦은 재생 끝은 이어서 듣기를 열지 않습니다.
    playing = _machine()
    playing.playback_began()
    assert playing.stop() == []
    assert playing.playback_ended(is_completed=False) == []


def test_emergency_stop_keeps_the_mute() -> None:
    machine = _machine()
    machine.set_muted(True)

    assert machine.stop() == []
    assert machine.state is ListeningState.MUTED


# ── 호출 연습(첫 설정 화면) ─────────────────────────────────────


def _trial_machine() -> ListeningMachine:
    machine = _machine(replace(_RULES, wake_trial_hold_seconds=1.0))  # 4토막
    machine.set_wake_trial(True)
    return machine


def test_wake_trial_chimes_and_returns_to_standby_without_sending_speech() -> None:
    machine = _trial_machine()

    called = _wake(machine)
    held = _quiet(machine, 3)
    back = _quiet(machine)

    # 대기 → 호출(듣는 모습) → 응답음 → 대기. 말은 넘기지 않습니다.
    assert called == [_LISTENING, _CHIME]
    assert held == []
    assert back == [_STANDBY]
    assert machine.state is ListeningState.STANDBY


def test_wake_trial_counts_three_calls_in_a_row() -> None:
    machine = _trial_machine()

    effects: list[Effect] = []
    for _ in range(3):
        effects += _wake(machine)
        effects += _quiet(machine, 4)

    assert effects == [_LISTENING, _CHIME, _STANDBY] * 3


def test_wake_trial_ignores_a_call_while_it_is_still_showing_the_last_one() -> None:
    machine = _trial_machine()

    first = _wake(machine)
    again = _wake(machine)

    # 듣는 모습을 보이는 동안의 호출은 같은 호출로 봅니다.
    assert first == [_LISTENING, _CHIME]
    assert again == []


def test_wake_trial_also_answers_the_call_button() -> None:
    machine = _trial_machine()

    assert machine.call() == [_LISTENING, _CHIME]
    assert _quiet(machine, 4) == [_STANDBY]


def test_wake_trial_sends_nothing_on_plain_speech_or_after_playback() -> None:
    machine = _trial_machine()

    # 재생이 끝나도 이어서 듣지 않고, 말소리만으로는 시작하지 않습니다.
    machine.playback_began()
    assert machine.playback_ended(is_completed=True) == []
    assert [*_speech(machine), *_speech(machine), *_quiet(machine, 4)] == []


def test_muting_ends_the_wake_trial_call() -> None:
    machine = _trial_machine()
    _wake(machine)

    assert machine.set_muted(True) == [ReportState(ListeningState.MUTED)]
    assert machine.set_muted(False) == [_STANDBY]
    assert _quiet(machine, 4) == []


def test_turning_the_wake_trial_off_listens_as_usual() -> None:
    machine = _trial_machine()
    machine.set_wake_trial(False)

    assert _wake(machine) == [_LISTENING, BeginUtterance("u1"), _CHIME]


def test_losing_the_backend_turns_the_wake_trial_off() -> None:
    # 끊긴 사이에 첫 설정을 마쳤을 수 있으므로 끕니다. 첫 설정 전이면 다시 붙을 때 백엔드가 켭니다.
    machine = _trial_machine()
    _wake(machine)

    machine.reset()

    assert machine.is_wake_trial is False
    assert _wake(machine) == [_LISTENING, BeginUtterance("u1"), _CHIME]


# ── 말 끝 판단을 말버릇에 맞추기 ─────────────────────────────────

_ADAPTIVE = replace(_RULES, adapts_speech_end=True, speech_end_max_seconds=2.0)


def _say_and_stop(machine: ListeningMachine) -> list[Effect]:
    """호출하고 말한 뒤, 말이 끝났다고 넘길 때까지 조용히 있습니다. 조용했던 토막마다의 일을 돌려줍니다."""
    _wake(machine)
    _speech(machine)
    _speech(machine)
    effects: list[Effect] = []
    while machine.state is ListeningState.LISTENING:
        effects += _quiet(machine)
    return effects


def _quiet_frames_until_end(machine: ListeningMachine) -> int:
    """말이 끝났다고 넘기기까지 조용했던 토막의 수."""
    return sum(isinstance(effect, SendAudio) for effect in _say_and_stop(machine))


def test_the_end_of_speech_is_fixed_unless_it_is_turned_on() -> None:
    machine = _machine()

    _say_and_stop(machine)
    _quiet(machine)
    _speech(machine)
    _speech(machine)

    assert not machine.adapts_speech_end
    assert machine.speech_end_seconds == 0.75
    assert _quiet_frames_until_end(machine) == 3


def test_speaking_again_right_after_being_cut_makes_it_wait_longer() -> None:
    machine = _machine(_ADAPTIVE)
    assert _quiet_frames_until_end(machine) == 3

    # 넘긴 뒤 한 토막 쉬고 다시 말합니다. 쉬고 있었을 뿐입니다(쉼 1.0초).
    _quiet(machine)
    resumed = [*_speech(machine), *_speech(machine)]

    # 다시 한 말은 넘기지 않지만(호출어가 없음), 다음부터는 더 기다립니다.
    assert resumed == []
    assert 0.75 < machine.speech_end_seconds < 1.0
    assert _quiet_frames_until_end(machine) == 4


def test_being_cut_again_and_again_stops_at_the_limit() -> None:
    machine = _machine(_ADAPTIVE)

    for _ in range(30):
        _say_and_stop(machine)
        _speech(machine)
        _speech(machine)

    assert machine.speech_end_seconds == 2.0


def test_friday_starting_to_answer_is_not_taken_for_the_user_speaking_again() -> None:
    machine = _machine(_ADAPTIVE)
    _say_and_stop(machine)

    machine.playback_began()
    _speech(machine)
    _speech(machine)

    assert machine.speech_end_seconds == 0.75


def test_speech_long_after_the_end_is_a_new_utterance_not_a_cut() -> None:
    machine = _machine(_ADAPTIVE)
    _say_and_stop(machine)

    # 한도(2.0초)를 넘도록 조용했습니다.
    _quiet(machine, 6)
    _speech(machine)
    _speech(machine)

    assert machine.speech_end_seconds == 0.75


def test_turning_it_off_goes_back_to_the_configured_length() -> None:
    machine = _machine(_ADAPTIVE)
    _say_and_stop(machine)
    _speech(machine)
    _speech(machine)
    learned = machine.speech_end_seconds

    machine.set_adapts_speech_end(False)

    assert learned > 0.75
    assert (machine.adapts_speech_end, machine.speech_end_seconds) == (False, 0.75)
    assert _quiet_frames_until_end(machine) == 3


def test_it_can_be_turned_on_while_running() -> None:
    machine = _machine()

    machine.set_adapts_speech_end(True)
    _say_and_stop(machine)
    _speech(machine)
    _speech(machine)

    # 한도를 정해 두지 않은 설정이면 켜도 길이는 그대로입니다.
    assert machine.adapts_speech_end
    assert machine.speech_end_seconds == 0.75
