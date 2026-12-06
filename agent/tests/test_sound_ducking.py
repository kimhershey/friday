"""
@file test_sound_ducking.py
@description 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮추고 되돌리는 처리기의 테스트입니다(VR-17).
@module agent.tests.test_sound_ducking
"""

import asyncio

import pytest

from agent.audio.sound_ducking import DuckedVolume, SoundDucker
from agent.tests.sound_fakes import FakeDuckingMemory, FakeProgramVolumes
from agent.tests.voice_fakes import until

_RATIO = 0.3
_DELAY_SECONDS = 0.05
_WEEK_SECONDS = 7 * 24 * 60 * 60


class _Clock:
    def __init__(self) -> None:
        self.time = 1_000_000.0

    def __call__(self) -> float:
        return self.time


def _ducker(
    volumes: FakeProgramVolumes, memory: FakeDuckingMemory, clock: _Clock | None = None
) -> SoundDucker:
    return SoundDucker(
        volumes,
        memory,
        ratio=_RATIO,
        restore_delay_seconds=_DELAY_SECONDS,
        now=clock or _Clock(),
    )


async def _lowered(volumes: FakeProgramVolumes, key: str, level: float) -> None:
    await until(lambda: volumes.levels[key] == pytest.approx(level))


async def test_playing_programs_are_lowered_while_friday_speaks_and_restored_after() -> None:
    volumes = FakeProgramVolumes(music=0.8, video=0.5, paused=1.0)
    volumes.playing.discard("paused")
    memory = FakeDuckingMemory()
    ducker = _ducker(volumes, memory)

    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)

    # 소리를 내고 있지 않은 프로그램은 건드리지 않습니다.
    assert volumes.levels == pytest.approx({"music": 0.24, "video": 0.15, "paused": 1.0})
    assert set(memory.saved) == {"music", "video"}

    ducker.speech_ended()
    await _lowered(volumes, "music", 0.8)

    assert volumes.levels == pytest.approx({"music": 0.8, "video": 0.5, "paused": 1.0})
    assert memory.saved == {}


async def test_speech_that_follows_right_away_keeps_the_volume_low() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    ducker = _ducker(volumes, FakeDuckingMemory())

    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    ducker.speech_ended()
    ducker.speech_started()
    await asyncio.sleep(_DELAY_SECONDS * 3)

    # 되돌리지도, 낮춘 값을 또 낮추지도 않습니다.
    assert volumes.writes == [{"music": pytest.approx(0.24)}]

    ducker.speech_ended()
    await _lowered(volumes, "music", 0.8)


async def test_a_volume_the_user_changed_meanwhile_is_left_alone() -> None:
    volumes = FakeProgramVolumes(music=0.8, video=0.5)
    memory = FakeDuckingMemory()
    ducker = _ducker(volumes, memory)

    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    volumes.levels["music"] = 0.6
    ducker.speech_ended()
    await _lowered(volumes, "video", 0.5)

    assert volumes.levels["music"] == 0.6
    assert memory.saved == {}


async def test_a_program_that_was_closed_is_restored_when_it_comes_back() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    memory = FakeDuckingMemory()
    ducker = _ducker(volumes, memory)

    # 1) 낮춘 사이에 프로그램이 꺼집니다. 낮춘 값은 운영체제가 기억합니다.
    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    del volumes.levels["music"]
    ducker.speech_ended()
    await asyncio.sleep(_DELAY_SECONDS * 3)

    assert set(memory.saved) == {"music"}

    # 2) 다시 켜져 소리를 낼 때 프라이데이가 말하면, 더 낮추지 않고 끝난 뒤 원래 음량으로 되돌립니다.
    volumes.levels["music"] = 0.24
    ducker.speech_started()
    await asyncio.sleep(_DELAY_SECONDS)
    assert volumes.levels["music"] == pytest.approx(0.24)
    ducker.speech_ended()
    await _lowered(volumes, "music", 0.8)

    assert memory.saved == {}


async def test_recover_restores_what_a_crash_left_lowered() -> None:
    clock = _Clock()
    volumes = FakeProgramVolumes(music=0.24, video=0.9)
    memory = FakeDuckingMemory(
        music=DuckedVolume(original=0.8, lowered=0.24, at=clock.time - 60),
        # 사용자가 그 뒤에 음량을 바꾼 프로그램.
        video=DuckedVolume(original=0.5, lowered=0.15, at=clock.time - 60),
        # 꺼져 있는 프로그램: 얼마 전 것은 기억하고, 오래된 것은 잊습니다.
        recent=DuckedVolume(original=1.0, lowered=0.3, at=clock.time - 60),
        old=DuckedVolume(original=1.0, lowered=0.3, at=clock.time - _WEEK_SECONDS - 1),
    )
    ducker = _ducker(volumes, memory, clock)

    await ducker.recover()

    assert volumes.levels == pytest.approx({"music": 0.8, "video": 0.9})
    assert set(memory.saved) == {"recent"}


async def test_closing_restores_without_waiting() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    memory = FakeDuckingMemory()
    ducker = SoundDucker(volumes, memory, ratio=_RATIO, restore_delay_seconds=0.0)

    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    await ducker.aclose()

    assert volumes.levels["music"] == pytest.approx(0.8)
    assert memory.saved == {}


async def test_a_failure_to_change_volumes_does_not_break_speaking() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    ducker = _ducker(volumes, FakeDuckingMemory())

    # 음량을 다루지 못해도 예외가 새지 않습니다.
    volumes.is_broken = True
    ducker.speech_started()
    ducker.speech_ended()
    await asyncio.sleep(_DELAY_SECONDS * 3)
    assert volumes.levels["music"] == 0.8

    # 다시 다룰 수 있게 되면 그대로 동작합니다.
    volumes.is_broken = False
    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    ducker.speech_ended()
    await _lowered(volumes, "music", 0.8)


async def test_a_failed_restore_is_tried_again_next_time() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    memory = FakeDuckingMemory()
    ducker = _ducker(volumes, memory)

    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    volumes.is_broken = True
    ducker.speech_ended()
    await asyncio.sleep(_DELAY_SECONDS * 3)

    assert set(memory.saved) == {"music"}

    volumes.is_broken = False
    await ducker.recover()

    assert volumes.levels["music"] == pytest.approx(0.8)
    assert memory.saved == {}


async def test_nothing_is_written_when_no_other_program_is_playing() -> None:
    volumes = FakeProgramVolumes(music=0.8, silent=0.0)
    volumes.playing.discard("music")
    memory = FakeDuckingMemory()
    ducker = _ducker(volumes, memory)

    ducker.speech_started()
    ducker.speech_ended()
    await asyncio.sleep(_DELAY_SECONDS * 3)

    assert volumes.writes == []
    assert memory.saved == {}


async def test_turning_it_off_restores_now_and_stops_lowering() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    memory = FakeDuckingMemory()
    ducker = SoundDucker(volumes, memory, ratio=_RATIO, restore_delay_seconds=30.0)

    # 1) 낮춘 동안에 끄면 되돌리는 틈을 기다리지 않고 되돌립니다.
    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    ducker.set_enabled(False)
    await _lowered(volumes, "music", 0.8)
    assert ducker.is_enabled is False

    # 2) 꺼 둔 동안에는 낮추지 않습니다.
    ducker.speech_ended()
    ducker.speech_started()
    await asyncio.sleep(_DELAY_SECONDS)
    assert len(volumes.writes) == 2

    # 3) 다시 켜면 다음 말부터 낮춥니다.
    ducker.speech_ended()
    ducker.set_enabled(True)
    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    await ducker.aclose()
    assert memory.saved == {}


async def test_one_that_starts_turned_off_does_nothing_until_turned_on() -> None:
    volumes = FakeProgramVolumes(music=0.8)
    ducker = SoundDucker(
        volumes, FakeDuckingMemory(), ratio=_RATIO, restore_delay_seconds=0.0, is_enabled=False
    )

    ducker.speech_started()
    await asyncio.sleep(_DELAY_SECONDS)
    assert volumes.writes == []

    ducker.speech_ended()
    ducker.set_enabled(True)
    ducker.speech_started()
    await _lowered(volumes, "music", 0.24)
    await ducker.aclose()
