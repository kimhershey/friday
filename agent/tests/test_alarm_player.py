"""
@file test_alarm_player.py
@description 알람음(HST-AUD)이 울려야 하는 동안 점점 크게 되풀이되고, 목록이 비면 바로 그치는지 확인합니다(SC-02).
@module agent.tests.test_alarm_player
"""

import array
import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from agent.audio.alarm_player import AlarmPlayer
from agent.audio.alarm_tone import ALARM_SAMPLE_RATE, alarm_volume, build_alarm_cycle, scale_pcm
from agent.audio.ports import AudioDeviceError
from agent.tests.voice_fakes import FakeSpeaker
from shared.config.settings import AlarmSettings
from shared.protocol.alarm_link import RingingAlarm

_START = datetime(2026, 12, 3, 22, 0, tzinfo=UTC)
_SETTINGS = AlarmSettings(start_volume=0.2, ramp_seconds=60, max_ring_seconds=600, _env_file=None)


def _peak(audio: bytes) -> int:
    samples = array.array("h")
    samples.frombytes(audio)
    return max(abs(sample) for sample in samples)


def _alarm(run_id: str = "run-1", since: datetime = _START) -> RingingAlarm:
    return RingingAlarm(run_id=run_id, title="기상", ringing_since=since)


class _Clock:
    def __init__(self) -> None:
        self.now = _START

    def __call__(self) -> datetime:
        return self.now


# ── 알람음의 계산 ───────────────────────────────────────────


def test_one_cycle_is_two_beeps_and_a_rest() -> None:
    cycle = build_alarm_cycle()
    samples = array.array("h")
    samples.frombytes(cycle)

    assert len(samples) == ALARM_SAMPLE_RATE  # 한 바퀴는 1초
    # 처음은 울림, 끝은 쉼입니다.
    assert max(abs(sample) for sample in samples[: ALARM_SAMPLE_RATE // 10]) > 20000
    assert set(samples[-ALARM_SAMPLE_RATE // 2 :]) == {0}


@pytest.mark.parametrize(
    ("elapsed", "expected"),
    [(-5, 0.2), (0, 0.2), (30, 0.6), (60, 1.0), (600, 1.0)],
)
def test_the_volume_grows_evenly_to_full(elapsed: float, expected: float) -> None:
    assert alarm_volume(elapsed, start_volume=0.2, ramp_seconds=60) == pytest.approx(expected)


def test_without_a_ramp_the_alarm_is_loud_from_the_start() -> None:
    assert alarm_volume(0, start_volume=0.2, ramp_seconds=0) == 1.0


def test_scaling_makes_the_sound_quieter() -> None:
    cycle = build_alarm_cycle()

    assert _peak(scale_pcm(cycle, 0.5)) == pytest.approx(_peak(cycle) / 2, abs=1)
    assert _peak(scale_pcm(cycle, 0)) == 0
    assert len(scale_pcm(cycle, 0.5)) == len(cycle)


# ── 재생기 ───────────────────────────────────────────────


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def speaker() -> FakeSpeaker:
    return FakeSpeaker()


@pytest.fixture
async def player(speaker: FakeSpeaker, clock: _Clock) -> AsyncIterator[AlarmPlayer]:
    """돌고 있는 재생기. 끝나면 멈춥니다."""
    alarm_player = AlarmPlayer(speaker=speaker, settings=_SETTINGS, cycle_seconds=0.01, now=clock)
    stop_event = asyncio.Event()
    running = asyncio.create_task(alarm_player.run(stop_event))
    yield alarm_player
    stop_event.set()
    speaker.release()
    await running


async def _until(condition: object) -> None:
    """조건이 참이 될 때까지 잠깐씩 기다립니다."""
    assert callable(condition)
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.005)


async def test_nothing_sounds_until_an_alarm_rings(
    player: AlarmPlayer, speaker: FakeSpeaker
) -> None:
    await asyncio.sleep(0.05)

    assert speaker.played == []
    assert not player.is_ringing


async def test_the_alarm_repeats_and_gets_louder(
    player: AlarmPlayer, speaker: FakeSpeaker, clock: _Clock
) -> None:
    speaker.hold()
    player.set_alarms([_alarm()])
    await _until(lambda: len(speaker.played) == 1)
    clock.now = _START + timedelta(seconds=30)
    speaker.release()
    await _until(lambda: len(speaker.played) >= 3)
    player.set_alarms([])

    first, first_rate = speaker.played[0]
    later, _ = speaker.played[2]
    assert first_rate == ALARM_SAMPLE_RATE
    assert _peak(first) == pytest.approx(_peak(build_alarm_cycle()) * 0.2, abs=2)
    assert _peak(later) == pytest.approx(_peak(build_alarm_cycle()) * 0.6, abs=2)


async def test_an_empty_list_stops_the_sound_at_once(
    player: AlarmPlayer, speaker: FakeSpeaker
) -> None:
    speaker.hold()
    player.set_alarms([_alarm()])
    await _until(lambda: len(speaker.played) == 1)

    player.set_alarms([])
    speaker.release()
    await _until(lambda: speaker.stop_count >= 1)
    count = len(speaker.played)
    await asyncio.sleep(0.05)

    # 그친 뒤에는 더 내지 않습니다.
    assert len(speaker.played) == count
    assert not player.is_ringing


async def test_a_new_alarm_starts_quietly_again(
    player: AlarmPlayer, speaker: FakeSpeaker, clock: _Clock
) -> None:
    clock.now = _START + timedelta(seconds=120)
    speaker.hold()
    player.set_alarms([_alarm(), _alarm("run-2", since=clock.now)])
    await _until(lambda: len(speaker.played) == 1)
    player.set_alarms([])
    speaker.release()

    # 먼저 울리던 알람은 이미 가장 크지만, 새로 울리는 알람에 맞춰 처음 크기부터 키웁니다.
    assert _peak(speaker.played[0][0]) == pytest.approx(_peak(build_alarm_cycle()) * 0.2, abs=2)


async def test_no_sound_while_the_user_is_speaking(speaker: FakeSpeaker, clock: _Clock) -> None:
    is_speaking = True
    alarm_player = AlarmPlayer(
        speaker=speaker,
        settings=_SETTINGS,
        is_quiet=lambda: is_speaking,
        cycle_seconds=0.01,
        now=clock,
    )
    stop_event = asyncio.Event()
    running = asyncio.create_task(alarm_player.run(stop_event))
    alarm_player.set_alarms([_alarm()])

    await asyncio.sleep(0.15)
    silent = len(speaker.played)
    is_speaking = False
    await _until(lambda: len(speaker.played) >= 1)
    stop_event.set()
    await running

    assert silent == 0


async def test_an_alarm_past_the_limit_stops_by_itself(
    player: AlarmPlayer, speaker: FakeSpeaker, clock: _Clock
) -> None:
    # 작업 실행기와 끊긴 채로 한도를 넘겼습니다.
    clock.now = _START + timedelta(seconds=601)
    player.set_alarms([_alarm()])
    await asyncio.sleep(0.05)

    assert speaker.played == []
    assert not player.is_ringing


async def test_a_broken_device_does_not_stop_the_player(clock: _Clock) -> None:
    class _BrokenSpeaker(FakeSpeaker):
        async def play(self, audio: bytes, sample_rate: int) -> None:
            self.played.append((audio, sample_rate))
            raise AudioDeviceError

    speaker = _BrokenSpeaker()
    alarm_player = AlarmPlayer(speaker=speaker, settings=_SETTINGS, cycle_seconds=0.01, now=clock)
    stop_event = asyncio.Event()
    running = asyncio.create_task(alarm_player.run(stop_event))
    alarm_player.set_alarms([_alarm()])
    await _until(lambda: len(speaker.played) == 1)

    # 장치를 못 써도 멈추지 않고, 멈추라는 신호에는 바로 따릅니다.
    assert not running.done()
    stop_event.set()
    async with asyncio.timeout(2):
        await running
