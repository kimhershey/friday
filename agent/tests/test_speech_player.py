"""
@file test_speech_player.py
@description 음성 재생 대기열(HST-AUD-04)이 받은 순서대로 내고, 진행을 알리고, 멈추면 남은 소리를 버리는지 확인합니다.
@module agent.tests.test_speech_player
"""

import asyncio
import itertools
from collections.abc import AsyncIterator

import pytest

from agent.audio.failure_tone import build_failure_tone
from agent.audio.level_meter import Levels
from agent.audio.speech_player import SpeechPlayer
from agent.audio.wake_tone import Tone
from agent.tests.voice_fakes import SAMPLE_RATE, FakeSpeaker, until

# 측정값 간격(33ms) 하나의 크기(바이트)와, 그만큼의 소리.
_PIECE_BYTES = 528 * 2
_PIECE = b"\x00\x10" * 528


class _Listener:
    """재생의 진행을 차례대로 적어 두는 가짜."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, object]] = []
        self.levels: list[Levels] = []

    async def playback_began(self, speech_id: str) -> None:
        self.events.append(("began", speech_id, None))

    async def segment_started(self, speech_id: str, segment: int) -> None:
        self.events.append(("segment", speech_id, segment))

    async def speaker_levels(self, levels: Levels) -> None:
        self.levels.append(levels)

    async def playback_finished(self, speech_id: str, *, is_completed: bool) -> None:
        self.events.append(("finished", speech_id, is_completed))

    def has_finished(self, speech_id: str) -> bool:
        return any(event[:2] == ("finished", speech_id) for event in self.events)


@pytest.fixture
def speaker() -> FakeSpeaker:
    return FakeSpeaker()


@pytest.fixture
def listener() -> _Listener:
    return _Listener()


@pytest.fixture
async def player(speaker: FakeSpeaker, listener: _Listener) -> AsyncIterator[SpeechPlayer]:
    speech_player = SpeechPlayer(speaker, listener)
    task = asyncio.create_task(speech_player.run())
    yield speech_player
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def _settle() -> None:
    """돌던 일이 더 나아가지 않을 만큼 차례를 넘깁니다."""
    for _ in range(20):
        await asyncio.sleep(0)


async def test_plays_in_order_and_reports_progress(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    first, second, third = _PIECE, b"\x00\x20" * 528, b"\x00\x30" * 528

    player.add_audio("s1", 0, SAMPLE_RATE, first)
    player.add_audio("s1", 0, SAMPLE_RATE, second)
    player.add_audio("s1", 2, SAMPLE_RATE, third)
    player.add_end("s1", has_failed=False)
    await until(lambda: listener.has_finished("s1"))

    assert speaker.played_audio() == first + second + third
    # 문장 하나가 여러 조각으로 와도 시작은 한 번만 알립니다. 문장의 번호는 건너뛸 수 있습니다.
    assert listener.events == [
        ("began", "s1", None),
        ("segment", "s1", 0),
        ("segment", "s1", 2),
        ("finished", "s1", True),
    ]
    assert speaker.flush_count == 1


async def test_long_audio_is_played_in_measured_pieces(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    # 세 간격과, 재지 않을 만큼 짧은 자투리.
    audio = _PIECE * 3 + b"\x00\x10" * 20

    player.add_audio("s1", 0, SAMPLE_RATE, audio)
    player.add_end("s1", has_failed=False)
    await until(lambda: listener.has_finished("s1"))

    assert [len(piece) for piece, _rate in speaker.played] == [_PIECE_BYTES] * 3 + [40]
    assert speaker.played_audio() == audio
    assert len(listener.levels) == 3
    assert all(levels.overall > 0 for levels in listener.levels)


async def test_stop_discards_what_is_left(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.hold()
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE * 3)
    player.add_audio("s1", 1, SAMPLE_RATE, _PIECE)
    player.add_end("s1", has_failed=False)
    await until(lambda: len(speaker.played) == 1)

    was_stopped = await player.stop("s1")
    await _settle()

    assert was_stopped
    assert speaker.stop_count == 1
    assert len(speaker.played) == 1
    # 멈춘 말하기는 끝났다고 알리지 않습니다. 까닭은 멈춘 쪽이 알립니다.
    assert listener.events == [("began", "s1", None), ("segment", "s1", 0)]
    assert listener.levels == []


async def test_late_audio_of_a_stopped_speech_is_dropped(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.hold()
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    await until(lambda: len(speaker.played) == 1)
    await player.stop("s1")
    speaker.release()

    # 멈춘 뒤에 뒤늦게 도착한 조각과 끝 표시입니다.
    player.add_audio("s1", 1, SAMPLE_RATE, _PIECE)
    player.add_end("s1", has_failed=False)
    player.add_audio("s2", 0, SAMPLE_RATE, _PIECE)
    player.add_end("s2", has_failed=False)
    await until(lambda: listener.has_finished("s2"))

    assert len(speaker.played) == 2
    assert not listener.has_finished("s1")
    assert listener.events[-3:] == [
        ("began", "s2", None),
        ("segment", "s2", 0),
        ("finished", "s2", True),
    ]


async def test_stop_while_waiting_for_the_last_sound(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    await until(lambda: len(speaker.played) == 1)
    speaker.hold()
    player.add_end("s1", has_failed=False)
    await until(lambda: speaker.flush_count == 1)

    await player.stop("s1")
    await _settle()

    assert not listener.has_finished("s1")


async def test_stop_of_an_unknown_speech_does_nothing(
    player: SpeechPlayer, speaker: FakeSpeaker
) -> None:
    assert not await player.stop("nothing")
    assert await player.stop_all() == []
    assert speaker.stop_count == 0


async def test_stop_all_returns_every_stopped_speech(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.hold()
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    player.add_end("s1", has_failed=False)
    player.add_audio("s2", 0, SAMPLE_RATE, _PIECE)
    await until(lambda: len(speaker.played) == 1)

    stopped = await player.stop_all()
    await _settle()

    assert stopped == ["s1", "s2"]
    assert speaker.stop_count == 1
    assert len(speaker.played) == 1
    assert not listener.has_finished("s1")


async def test_stopping_a_waiting_speech_leaves_the_playing_one(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.hold()
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    player.add_end("s1", has_failed=False)
    player.add_audio("s2", 0, SAMPLE_RATE, _PIECE)
    await until(lambda: len(speaker.played) == 1)

    was_stopped = await player.stop("s2")
    speaker.release()
    await until(lambda: listener.has_finished("s1"))
    await _settle()

    assert was_stopped
    assert speaker.stop_count == 0
    assert len(speaker.played) == 1
    assert listener.events[-1] == ("finished", "s1", True)


async def test_failed_speech_finishes_as_not_completed(
    player: SpeechPlayer, listener: _Listener
) -> None:
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    player.add_end("s1", has_failed=True)
    await until(lambda: listener.has_finished("s1"))

    assert listener.events[-1] == ("finished", "s1", False)


@pytest.fixture
def tone() -> Tone:
    built = build_failure_tone(0.3)
    assert built is not None
    return built


@pytest.fixture
async def toned_player(
    speaker: FakeSpeaker, listener: _Listener, tone: Tone
) -> AsyncIterator[SpeechPlayer]:
    """안내음을 가진 재생 대기열."""
    speech_player = SpeechPlayer(speaker, listener, failure_tone=tone)
    task = asyncio.create_task(speech_player.run())
    yield speech_player
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_failed_speech_ends_with_the_failure_tone(
    toned_player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener, tone: Tone
) -> None:
    toned_player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    toned_player.add_end("s1", has_failed=True)
    await until(lambda: listener.has_finished("s1"))

    # 받은 데까지 내고, 말 대신 안내음을 낸 뒤에 끝났다고 알립니다(VR-18).
    assert speaker.played == [(_PIECE, SAMPLE_RATE), (tone.audio, tone.sample_rate)]
    assert listener.events[-1] == ("finished", "s1", False)
    assert speaker.flush_count == 2


async def test_failure_tone_is_played_even_without_any_audio(
    toned_player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener, tone: Tone
) -> None:
    toned_player.add_end("s1", has_failed=True)
    await until(lambda: listener.has_finished("s1"))

    # 첫 문장부터 만들지 못했어도 조용히 넘어가지 않습니다.
    assert speaker.played == [(tone.audio, tone.sample_rate)]
    assert listener.events == [("finished", "s1", False)]


async def test_completed_speech_plays_no_failure_tone(
    toned_player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    toned_player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    toned_player.add_end("s1", has_failed=False)
    await until(lambda: listener.has_finished("s1"))

    assert speaker.played == [(_PIECE, SAMPLE_RATE)]
    assert listener.events[-1] == ("finished", "s1", True)


async def test_stop_silences_the_failure_tone(
    toned_player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.hold()
    toned_player.add_end("s1", has_failed=True)
    await until(lambda: len(speaker.played) == 1)

    was_stopped = await toned_player.stop("s1")
    await _settle()

    # 안내음을 내는 중에도 멈출 수 있고, 멈춘 말하기는 끝났다고 알리지 않습니다.
    assert was_stopped
    assert speaker.stop_count == 1
    assert listener.events == []


async def test_a_broken_speaker_during_the_tone_still_ends_the_speech(
    toned_player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.is_broken = True
    toned_player.add_end("s1", has_failed=True)
    await until(lambda: listener.has_finished("s1"))

    assert listener.events == [("finished", "s1", False)]


def test_failure_tone_is_not_built_when_its_volume_is_zero() -> None:
    assert build_failure_tone(0) is None


def _pitch(samples: list[int]) -> float:
    """소리의 높이를 견줄 값(표본 하나에 0을 위로 지나는 횟수)."""
    rises = sum(1 for before, after in itertools.pairwise(samples) if before < 0 <= after)
    return rises / len(samples)


def test_failure_tone_falls_so_it_is_not_taken_for_the_wake_tone(tone: Tone) -> None:
    samples = list(memoryview(tone.audio).cast("h"))
    quarter = len(samples) // 4

    # 앞쪽이 뒤쪽보다 높은 음입니다(호출 응답음과 반대).
    assert _pitch(samples[:quarter]) > _pitch(samples[-quarter * 2 :])
    assert max(abs(value) for value in samples) <= 0.3 * 32767 + 1


async def test_speech_without_audio_finishes_as_not_completed(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    player.add_end("s1", has_failed=False)
    await until(lambda: listener.has_finished("s1"))

    assert listener.events == [("finished", "s1", False)]
    assert speaker.played == []
    assert speaker.flush_count == 0


async def test_a_broken_speaker_ends_the_speech_and_the_next_one_still_plays(
    player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener
) -> None:
    speaker.is_broken = True
    player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    player.add_audio("s1", 1, SAMPLE_RATE, _PIECE)
    player.add_end("s1", has_failed=False)
    await until(lambda: listener.has_finished("s1"))

    # 장치가 돌아온 뒤의 말하기는 그대로 냅니다. 재생기는 멈추지 않습니다.
    speaker.is_broken = False
    player.add_audio("s2", 0, SAMPLE_RATE, _PIECE)
    player.add_end("s2", has_failed=False)
    await until(lambda: listener.has_finished("s2"))

    finished = [event for event in listener.events if event[0] == "finished"]
    assert finished == [("finished", "s1", False), ("finished", "s2", True)]
    # 내지 못한 말하기의 남은 소리는 버렸습니다.
    assert speaker.played == [(_PIECE, SAMPLE_RATE)]


class _Watcher:
    """소리가 나는 동안을 받아 적습니다."""

    def __init__(self) -> None:
        self.events: list[str] = []

    def speech_started(self) -> None:
        self.events.append("started")

    def speech_ended(self) -> None:
        self.events.append("ended")


@pytest.fixture
def watcher() -> _Watcher:
    return _Watcher()


@pytest.fixture
async def watched_player(
    speaker: FakeSpeaker, listener: _Listener, watcher: _Watcher, tone: Tone
) -> AsyncIterator[SpeechPlayer]:
    speech_player = SpeechPlayer(speaker, listener, failure_tone=tone, watcher=watcher)
    task = asyncio.create_task(speech_player.run())
    yield speech_player
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_the_watcher_hears_when_sound_starts_and_ends(
    watched_player: SpeechPlayer, speaker: FakeSpeaker, listener: _Listener, watcher: _Watcher
) -> None:
    speaker.hold()
    watched_player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    watched_player.add_audio("s1", 1, SAMPLE_RATE, _PIECE)
    watched_player.add_end("s1", has_failed=False)
    await until(lambda: watcher.events == ["started"])

    # 문장이 이어져도 시작은 한 번만 알리고, 다 낸 뒤에 끝을 알립니다(VR-17).
    speaker.release()
    await until(lambda: listener.has_finished("s1"))
    assert watcher.events == ["started", "ended"]

    # 다음 말하기에서 다시 알립니다.
    watched_player.add_audio("s2", 0, SAMPLE_RATE, _PIECE)
    watched_player.add_end("s2", has_failed=False)
    await until(lambda: listener.has_finished("s2"))
    assert watcher.events == ["started", "ended", "started", "ended"]


async def test_the_watcher_hears_the_end_when_speech_is_stopped(
    watched_player: SpeechPlayer, speaker: FakeSpeaker, watcher: _Watcher
) -> None:
    speaker.hold()
    watched_player.add_audio("s1", 0, SAMPLE_RATE, _PIECE)
    watched_player.add_end("s1", has_failed=False)
    await until(lambda: watcher.events == ["started"])

    assert await watched_player.stop("s1")

    assert watcher.events == ["started", "ended"]
    speaker.release()


async def test_the_watcher_is_not_told_about_speech_that_made_no_sound(
    speaker: FakeSpeaker, listener: _Listener
) -> None:
    watcher = _Watcher()
    silent_player = SpeechPlayer(speaker, listener, watcher=watcher)
    task = asyncio.create_task(silent_player.run())

    silent_player.add_end("s1", has_failed=False)
    await until(lambda: listener.has_finished("s1"))
    assert not await silent_player.stop("s1")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert watcher.events == []


async def test_the_watcher_hears_the_failure_tone_as_sound(
    watched_player: SpeechPlayer, listener: _Listener, watcher: _Watcher
) -> None:
    watched_player.add_end("s1", has_failed=True)
    await until(lambda: listener.has_finished("s1"))

    assert watcher.events == ["started", "ended"]
