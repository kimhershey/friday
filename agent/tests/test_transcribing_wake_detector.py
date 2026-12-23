"""
@file test_transcribing_wake_detector.py
@description 말의 첫머리를 인식기로 받아 적어 호출어를 가리는 감지기를 가짜 인식기로 확인합니다(HST-WAKE-01).
@module agent.tests.test_transcribing_wake_detector
"""

import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import pytest

from agent.tests.voice_fakes import (
    FRAME_SECONDS,
    SAMPLE_RATE,
    SILENCE_FRAME,
    FakeSpeechDetector,
    speech_frame,
)
from agent.wake.ports import WakeHit
from agent.wake.transcribing_wake_detector import TranscribingWakeWordDetector, WakeProbeRules
from agent.wake.wake_judge import HeardPhrase
from agent.wake.wake_phrase import WakePhrase
from shared.domain.listening import WakeReadiness

# 토막 하나가 1/32초이므로 그 배수로 둡니다.
_RULES = WakeProbeRules(
    speech_start_seconds=2 * FRAME_SECONDS,
    speech_end_seconds=4 * FRAME_SECONDS,
    probe_seconds=8 * FRAME_SECONDS,
    pre_roll_seconds=2 * FRAME_SECONDS,
    more_speech_seconds=3 * FRAME_SECONDS,
    result_wait_seconds=40 * FRAME_SECONDS,
)


@dataclass(frozen=True)
class _Answer:
    """
    말 하나에 인식기가 내놓을 답.

    @param hinted: 호출어를 미리 알려 주고 받아 적은 글
    @param no_speech: 그때 알려 주는, 말이 없을 확률
    @param plain: 알려 주지 않고 받아 적은 글. 비우면 hinted와 같습니다.
    """

    hinted: str
    no_speech: float = 0.0
    plain: str | None = None


class _Recognizer:
    """받은 소리를 적어 두고, 정해 둔 답을 말마다 차례로 돌려주는 가짜 인식기."""

    def __init__(self, *answers: str | _Answer) -> None:
        self._answers = [
            answer if isinstance(answer, _Answer) else _Answer(answer) for answer in answers
        ]
        self._current = _Answer("")
        # 호출어를 알려 주고 받아 적은 소리와, 알려 주지 않고 다시 받아 적은 소리.
        self.heard: list[bytes] = []
        self.heard_again: list[bytes] = []
        self.done = threading.Event()
        self.hold = threading.Event()
        self.hold.set()
        self.error: Exception | None = None

    def transcribe(self, audio: bytes, sample_rate: int, *, with_hint: bool = True) -> HeardPhrase:
        assert sample_rate == SAMPLE_RATE
        # 같은 말을 다시 받아 적을 때는 그 말의 답에서 힌트 없는 글을 돌려줍니다.
        if not with_hint:
            self.heard_again.append(audio)
            plain = self._current.plain
            return HeardPhrase(self._current.hinted if plain is None else plain)
        self.hold.wait(timeout=2)
        self.heard.append(audio)
        self._current = self._answers.pop(0) if self._answers else _Answer("")
        self.done.set()
        if self.error is not None:
            raise self.error
        return HeardPhrase(self._current.hinted, self._current.no_speech)


class _Rig:
    """감지기와 가짜 인식기를 한데 묶은 시험대."""

    def __init__(self, *answers: str | _Answer, logs_text: bool = False) -> None:
        self.recognizer = _Recognizer(*answers)
        self.detector = TranscribingWakeWordDetector(
            sample_rate=SAMPLE_RATE,
            speech_detector=FakeSpeechDetector(),
            recognizer=self.recognizer,
            phrase=WakePhrase(),
            rules=_RULES,
            logs_text=logs_text,
        )

    def hear(self, *frames: bytes) -> list[WakeHit | None]:
        return [self.detector.detect(frame) for frame in frames]

    def hold_recognizer(self) -> None:
        """인식이 바로 끝나지 않게 붙들어 둡니다. `wait_for_recognizer`가 풀어 줍니다."""
        self.recognizer.hold.clear()

    def wait_for_recognizer(self) -> None:
        """붙들어 둔 인식을 풀고, 끝날 때까지 기다립니다."""
        self.recognizer.hold.set()
        assert self.recognizer.done.wait(timeout=2)
        # 다시 받아 적기까지 끝나 결과가 감지기에 닿을 틈을 줍니다.
        time.sleep(0.02)
        self.recognizer.done.clear()


class _RigMaker(Protocol):
    def __call__(self, *answers: str | _Answer) -> _Rig: ...


@pytest.fixture
def rig() -> Iterator[_RigMaker]:
    made: list[_Rig] = []

    def _make(*answers: str | _Answer) -> _Rig:
        made.append(_Rig(*answers))
        return made[-1]

    yield _make
    for item in made:
        item.detector.close()


def _speech(count: int) -> list[bytes]:
    return [speech_frame(mark) for mark in range(1, count + 1)]


def test_the_opening_of_speech_is_recognized_and_wakes_once(rig: _RigMaker) -> None:
    bench = rig("프라이데이, 불 꺼 줘")
    bench.hold_recognizer()

    during = bench.hear(SILENCE_FRAME, *_speech(12))
    bench.wait_for_recognizer()
    after = bench.hear(*_speech(3))

    # 인식이 끝나기 전에는 알리지 않고, 끝난 뒤의 첫 토막에서 한 번만 알립니다.
    assert not any(during)
    assert [hit is not None for hit in after] == [True, False, False]
    # 말 한 번에 한 번만 인식합니다.
    assert len(bench.recognizer.heard) == 1


def test_only_the_opening_is_handed_to_the_recognizer(rig: _RigMaker) -> None:
    bench = rig("프라이데이")
    frames = _speech(20)

    bench.hear(SILENCE_FRAME, SILENCE_FRAME, SILENCE_FRAME, *frames)
    bench.wait_for_recognizer()

    heard = bench.recognizer.heard[0]
    # 말의 시작을 알아채기 전의 소리(조금)와 첫머리만 넘깁니다.
    assert heard.startswith(SILENCE_FRAME)
    assert frames[0] in heard
    assert frames[-1] not in heard
    assert len(heard) <= 12 * len(SILENCE_FRAME)


def test_speech_that_is_not_the_wake_word_does_not_wake(rig: _RigMaker) -> None:
    bench = rig("오늘 저녁 뭐 먹지")
    bench.hold_recognizer()

    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    after = bench.hear(*_speech(10))

    assert not any(after)
    # 같은 말이 이어지는 동안에는 다시 인식하지 않습니다.
    assert len(bench.recognizer.heard) == 1


def test_a_short_call_is_recognized_when_the_speech_ends(rig: _RigMaker) -> None:
    bench = rig("프라이데이")

    # 첫머리를 다 모으기 전에 말이 끝난 경우입니다.
    bench.hold_recognizer()
    bench.hear(*_speech(5), *[SILENCE_FRAME] * 4)
    bench.wait_for_recognizer()

    (hit,) = bench.hear(SILENCE_FRAME)
    # 호출만 했습니다. 뒤에 이어진 말이 없습니다.
    assert hit is not None
    assert not hit.has_more_speech


def test_each_new_speech_is_looked_at_again(rig: _RigMaker) -> None:
    bench = rig("음 그러니까", "프라이데이 알람 맞춰 줘")
    bench.hold_recognizer()

    bench.hear(*_speech(12), *[SILENCE_FRAME] * 6)
    bench.wait_for_recognizer()
    first = bench.hear(SILENCE_FRAME)
    bench.hold_recognizer()
    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    second = bench.hear(speech_frame(40))

    assert first == [None]
    assert second[0] is not None


def test_reset_forgets_a_result_still_on_its_way(rig: _RigMaker) -> None:
    bench = rig("프라이데이")
    bench.recognizer.hold.clear()

    bench.hear(*_speech(12))
    bench.detector.reset()
    bench.recognizer.hold.set()
    time.sleep(0.05)

    # 음소거하거나 연결이 끊겨 잊으라고 한 뒤에는, 그 전에 맡긴 인식으로 깨어나지 않습니다.
    assert not any(bench.hear(*[SILENCE_FRAME] * 3))


def test_a_wake_hit_carries_the_speech_from_its_start(rig: _RigMaker) -> None:
    bench = rig("프라이데이 오늘 날씨")
    bench.hold_recognizer()
    frames = _speech(14)

    bench.hear(SILENCE_FRAME, SILENCE_FRAME, SILENCE_FRAME, *frames[:12])
    bench.wait_for_recognizer()
    hit, *_rest = bench.hear(*frames[12:])

    # 인식을 기다리는 동안 이어진 말까지, 호출어가 든 말의 처음부터 지금 토막까지를 내줍니다(VR-03).
    assert hit is not None
    assert hit.has_more_speech
    assert hit.audio == b"".join([SILENCE_FRAME, *frames[:13]])
    assert hit.seconds == pytest.approx(14 * FRAME_SECONDS)


def test_speech_that_went_on_after_the_opening_counts_as_more(rig: _RigMaker) -> None:
    # 인식기는 첫머리에서 호출어만 받아 적었지만, 맡긴 뒤에도 말이 이어졌습니다.
    bench = rig("프라이데이")
    bench.hold_recognizer()

    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    (hit,) = bench.hear(speech_frame(50))

    assert hit is not None
    assert hit.has_more_speech


def test_speech_that_is_not_the_wake_word_is_dropped(rig: _RigMaker) -> None:
    bench = rig("오늘 저녁 뭐 먹지", "프라이데이")
    bench.hold_recognizer()
    first = _speech(12)

    bench.hear(*first, *[SILENCE_FRAME] * 6)
    bench.wait_for_recognizer()
    bench.hear(SILENCE_FRAME)
    bench.hold_recognizer()
    bench.hear(*[speech_frame(60)] * 5, *[SILENCE_FRAME] * 4)
    bench.wait_for_recognizer()
    (hit,) = bench.hear(SILENCE_FRAME)

    # 호출어가 아니었던 앞의 말은 뒤의 호출과 함께 나가지 않습니다(NF-07).
    assert hit is not None
    assert first[0] not in hit.audio
    assert speech_frame(60) in hit.audio


def test_speech_that_starts_while_waiting_is_looked_at_next(rig: _RigMaker) -> None:
    bench = rig("어 그래", "프라이데이 불 켜 줘")
    bench.hold_recognizer()

    # 앞의 말을 맡겨 둔 사이에 새 말이 시작됩니다.
    bench.hear(*_speech(5), *[SILENCE_FRAME] * 4)
    bench.hear(*[speech_frame(70)] * 6)
    bench.wait_for_recognizer()
    bench.hold_recognizer()
    bench.hear(*[speech_frame(71)] * 6)
    bench.wait_for_recognizer()
    (hit,) = bench.hear(speech_frame(72))

    assert hit is not None
    assert hit.audio.count(speech_frame(70)) == 6
    assert speech_frame(1) not in hit.audio


def test_a_result_that_takes_too_long_is_given_up(rig: _RigMaker) -> None:
    bench = rig("프라이데이")
    bench.hold_recognizer()

    waiting = bench.hear(*_speech(12), *[SILENCE_FRAME] * 45)
    bench.wait_for_recognizer()
    late = bench.hear(*[SILENCE_FRAME] * 3)

    # 한참 뒤에 깨어나면 사용자가 무엇을 불렀는지 알 수 없습니다. 늦은 결과는 버립니다.
    assert not any(waiting)
    assert not any(late)


def test_a_failing_recognizer_does_not_wake(rig: _RigMaker) -> None:
    bench = rig()
    bench.recognizer.error = RuntimeError("시험용 오류")

    bench.hear(*_speech(5), *[SILENCE_FRAME] * 4)
    bench.wait_for_recognizer()

    assert not any(bench.hear(*[SILENCE_FRAME] * 3))


def _is_ready(bench: _Rig) -> bool:
    """감지기가 호출어를 가릴 준비가 됐는지 지금 값을 읽습니다."""
    return bench.detector.is_ready


def test_ready_until_warm_up_starts_and_again_once_it_finishes(rig: _RigMaker) -> None:
    bench = rig("")
    before = _is_ready(bench)

    bench.hold_recognizer()
    bench.detector.warm_up()
    # 모델을 읽는 동안은 호출어를 가리지 못합니다(처음 켰을 때 몇 분 걸릴 수 있음).
    while_warming = _is_ready(bench)

    bench.wait_for_recognizer()
    after = _is_ready(bench)

    assert (before, while_warming, after) == (True, False, True)


def test_speech_while_warming_up_is_not_queued_and_later_calls_wake(rig: _RigMaker) -> None:
    # 첫 답은 미리 읽기(조용한 소리)에, 둘째 답은 준비된 뒤의 부름에 갑니다.
    bench = rig("", "프라이데이")
    bench.hold_recognizer()
    bench.detector.warm_up()

    during = bench.hear(*_speech(12), *[SILENCE_FRAME] * 5)
    bench.wait_for_recognizer()

    # 준비 중의 말은 인식에 맡기지 않습니다. 미리 읽은 소리 하나만 인식기에 갔습니다.
    assert not any(during)
    assert len(bench.recognizer.heard) == 1

    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    after = bench.hear(*_speech(2))

    assert after[0] is not None


def _wait_for(detector: TranscribingWakeWordDetector, readiness: WakeReadiness) -> None:
    """준비 상태가 바뀔 때까지 잠깐 기다립니다(인식하는 스레드가 바꿉니다)."""
    deadline = time.monotonic() + 2
    while detector.readiness is not readiness and time.monotonic() < deadline:
        time.sleep(0.005)
    assert detector.readiness is readiness


def test_readiness_is_ready_until_a_warm_up_is_asked(rig: _RigMaker) -> None:
    bench = rig("프라이데이")

    assert bench.detector.readiness is WakeReadiness.READY


def test_speech_heard_while_the_model_is_being_read_is_dropped(rig: _RigMaker) -> None:
    # 처음 켜면 모델을 내려받아 읽느라 몇 분이 걸립니다. 그동안 부른 말입니다.
    bench = rig("", "프라이데이")
    bench.hold_recognizer()
    bench.detector.warm_up()

    during = bench.hear(SILENCE_FRAME, *_speech(12), *[SILENCE_FRAME] * 6)

    # 준비 중이라고 알리고, 부른 말은 인식에 맡기지 않습니다(맡기면 줄을 서서 제때 답이 오지 않습니다).
    assert bench.detector.readiness is WakeReadiness.PREPARING
    assert not any(during)

    bench.wait_for_recognizer()
    _wait_for(bench.detector, WakeReadiness.READY)
    # 미리 읽기의 한 번만 인식기에 닿았습니다.
    assert len(bench.recognizer.heard) == 1

    # 준비가 끝난 뒤에 부르면 알아듣습니다.
    bench.hold_recognizer()
    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    (hit,) = bench.hear(speech_frame(40))
    assert hit is not None


def test_speech_that_goes_on_past_the_warm_up_is_not_looked_at_midway(rig: _RigMaker) -> None:
    bench = rig("", "프라이데이")
    bench.hold_recognizer()
    bench.detector.warm_up()

    # 준비 중에 시작된 말이 준비가 끝난 뒤까지 이어집니다.
    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    _wait_for(bench.detector, WakeReadiness.READY)
    after = bench.hear(*[speech_frame(mark) for mark in range(13, 30)])

    # 첫머리를 버린 말은 중간부터 가리지 않습니다. 다음 말부터 봅니다.
    assert not any(after)
    assert len(bench.recognizer.heard) == 1


def test_a_model_that_cannot_be_read_is_reported_and_recovers(rig: _RigMaker) -> None:
    bench = rig("", "프라이데이")
    bench.recognizer.error = RuntimeError("모델을 내려받지 못했습니다")
    bench.detector.warm_up()

    _wait_for(bench.detector, WakeReadiness.FAILED)

    # 다음 인식이 되면(인터넷이 돌아와 모델을 읽음) 준비된 것으로 돌아옵니다.
    bench.recognizer.error = None
    bench.recognizer.done.clear()
    bench.hold_recognizer()
    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    (hit,) = bench.hear(speech_frame(40))

    assert hit is not None
    assert bench.detector.readiness is WakeReadiness.READY


def test_a_failing_recognition_turns_readiness_to_failed(rig: _RigMaker) -> None:
    bench = rig("프라이데이")
    bench.recognizer.error = RuntimeError("모델이 없습니다")
    bench.hold_recognizer()

    bench.hear(*_speech(12))
    bench.wait_for_recognizer()

    _wait_for(bench.detector, WakeReadiness.FAILED)


def _judge(bench: _Rig) -> None:
    """말 한 번을 들려주고 인식이 끝나 가릴 때까지 돌립니다."""
    bench.hold_recognizer()
    bench.hear(SILENCE_FRAME, *_speech(12))
    bench.wait_for_recognizer()
    bench.hear(*_speech(1))


def test_the_judgement_is_logged_without_the_words(
    rig: _RigMaker, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="agent.wake.transcribing_wake_detector")

    _judge(rig("프라이데이, 불 꺼 줘"))
    _judge(rig("오늘 저녁 뭐 먹지"))

    # 호출어로 보았는지와 글자 수만 남기고, 들린 말은 남기지 않습니다.
    assert "들린 말을 호출어로 보았습니다" in caplog.text
    assert "들린 말을 호출어로 보지 않았습니다" in caplog.text
    assert "받아 적은 글 12자" in caplog.text
    assert "불 꺼 줘" not in caplog.text
    assert "저녁" not in caplog.text


def test_the_words_are_logged_only_while_the_debug_setting_is_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger="agent.wake.transcribing_wake_detector")
    bench = _Rig("오늘 저녁 뭐 먹지", logs_text=True)

    _judge(bench)
    bench.detector.close()

    assert "받아 적은 글: '오늘 저녁 뭐 먹지'" in caplog.text


def test_a_wake_word_made_up_over_music_does_not_wake(rig: _RigMaker) -> None:
    # 음악이나 효과음에서는 인식기가 미리 알려 준 호출어를 그대로 받아 적습니다. 말이 없을 확률이 높고,
    # 알려 주지 않고 다시 받아 적으면 아무 글도 나오지 않습니다.
    bench = rig(_Answer("프라이데이", no_speech=0.85, plain=""))

    _judge(bench)
    after = bench.hear(*_speech(3))

    assert not any(after)
    assert len(bench.recognizer.heard_again) == 1


def test_a_faint_call_wakes_once_the_second_look_agrees(rig: _RigMaker) -> None:
    # 음악이 깔린 방에서 부르면 말이 없을 확률이 높게 나옵니다. 다시 받아 적은 글이 호출어와 비슷하면 호출입니다.
    bench = rig(_Answer("프라이데이", no_speech=0.7, plain="프라이드에이 불 켜 줘"))
    bench.hold_recognizer()

    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    (hit,) = bench.hear(speech_frame(40))

    assert hit is not None


def test_a_call_the_hint_swallowed_still_wakes(rig: _RigMaker) -> None:
    # 호출어를 알려 주면 인식기가 그것을 이미 적은 글로 여겨 뒤의 명령만 받아 적기도 합니다.
    bench = rig(_Answer("오늘 날씨 알려줘", plain="프라이데이 오늘 날씨 알려줘"))
    bench.hold_recognizer()

    bench.hear(*_speech(12))
    bench.wait_for_recognizer()
    (hit,) = bench.hear(speech_frame(40))

    assert hit is not None
    assert hit.has_more_speech


def test_a_clear_call_is_recognized_only_once(rig: _RigMaker) -> None:
    bench = rig(_Answer("프라이데이", no_speech=0.05))

    _judge(bench)

    # 또렷하게 부른 말은 다시 받아 적지 않아, 깨어나는 데 걸리는 시간이 그대로입니다.
    assert len(bench.recognizer.heard) == 1
    assert bench.recognizer.heard_again == []


def test_the_reason_for_the_judgement_is_logged(
    rig: _RigMaker, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="agent.wake.transcribing_wake_detector")

    _judge(rig(_Answer("프라이데이", no_speech=0.85, plain="")))

    # 잘못 불릴 뻔한 소리는 까닭과 말이 없을 확률을 남겨, 나중에 로그로 가릴 수 있게 합니다.
    assert "들린 말을 호출어로 보지 않았습니다" in caplog.text
    assert "말소리가 흐리고 다시 받아 적은 글이 호출어와 다름" in caplog.text
    assert "말이 없을 확률 0.85" in caplog.text
