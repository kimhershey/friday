"""
@file test_stream_speaker.py
@description 스피커 어댑터(HST-AUD-02)가 소리를 차례로 내고, 바로 멈추며, 쉴 때 장치를 놓는지 가짜 흐름으로 확인합니다.
@module agent.tests.test_stream_speaker
"""

import asyncio

import pytest

from agent.audio.ports import AudioDeviceError
from agent.audio.stream_speaker import StreamSpeaker
from agent.tests.sound_fakes import FakeStream, FakeStreams

_RATE = 1000


def _speaker(streams: FakeStreams) -> StreamSpeaker:
    # 0.01초(10표본)가 남으면 `play`가 돌아오고, 0.05초(50표본) 쉬면 흐름을 멈춥니다.
    return StreamSpeaker(streams, lead_seconds=0.01, idle_close_seconds=0.05)


def _pcm(mark: int, sample_count: int) -> bytes:
    return bytes([mark, 0]) * sample_count


async def _started(task: asyncio.Task[None], streams: FakeStreams) -> FakeStream:
    """`play`가 흐름을 열고 기다리기 시작할 때까지 돌립니다."""
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    return streams.outputs[-1]


async def test_play_returns_about_when_the_sound_comes_out() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)

    playing = asyncio.create_task(speaker.play(_pcm(1, 100), _RATE))
    stream = await _started(playing, streams)
    stream.render(80)
    await asyncio.sleep(0.02)
    still_waiting = not playing.done()
    stream.render(10)
    await asyncio.wait_for(playing, timeout=1.0)

    # 남은 소리가 10표본이 될 때 돌아옵니다.
    assert still_waiting
    assert bytes(stream.played) == _pcm(1, 90)
    assert stream.sample_rate == _RATE


async def test_flush_waits_for_everything() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    playing = asyncio.create_task(speaker.play(_pcm(1, 30), _RATE))
    stream = await _started(playing, streams)
    stream.render(20)
    await asyncio.wait_for(playing, timeout=1.0)

    flushing = asyncio.create_task(speaker.flush())
    await asyncio.sleep(0.02)
    still_waiting = not flushing.done()
    # 장치가 더 달라고 하면 모자란 만큼은 조용한 소리로 채웁니다.
    last = stream.render(20)
    await asyncio.wait_for(flushing, timeout=1.0)

    assert still_waiting
    assert last == _pcm(1, 10) + bytes(20)


async def test_stop_silences_at_once_and_releases_the_waiters() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    playing = asyncio.create_task(speaker.play(_pcm(1, 100), _RATE))
    stream = await _started(playing, streams)
    stream.render(10)

    await speaker.stop()
    await asyncio.wait_for(playing, timeout=1.0)

    # 아직 나지 않은 소리는 버립니다. 그 뒤로 장치는 조용한 소리만 가져갑니다.
    assert stream.render(10) == bytes(20)
    assert bytes(stream.played) == _pcm(1, 10) + bytes(20)


async def test_sound_after_a_stop_plays_normally() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    playing = asyncio.create_task(speaker.play(_pcm(1, 100), _RATE))
    stream = await _started(playing, streams)
    await speaker.stop()
    await asyncio.wait_for(playing, timeout=1.0)

    again = asyncio.create_task(speaker.play(_pcm(2, 20), _RATE))
    await _started(again, streams)
    stream.render(20)
    await asyncio.wait_for(again, timeout=1.0)

    assert bytes(stream.played) == _pcm(2, 20)
    assert len(streams.outputs) == 1


async def test_another_sample_rate_waits_and_opens_a_new_stream() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    first = asyncio.create_task(speaker.play(_pcm(1, 10), _RATE))
    await asyncio.wait_for(first, timeout=1.0)
    old = streams.outputs[0]

    second = asyncio.create_task(speaker.play(_pcm(2, 10), 2 * _RATE))
    await _started(second, streams)
    opened_early = len(streams.outputs) > 1
    old.render(10)
    await asyncio.wait_for(second, timeout=1.0)

    # 앞의 소리를 다 낸 뒤에야 새 표본 주파수로 엽니다.
    assert not opened_early
    assert old.is_closed
    assert streams.outputs[1].sample_rate == 2 * _RATE
    assert streams.outputs[1].render(10) == _pcm(2, 10)


async def test_the_device_is_let_go_after_a_while_of_silence() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    await speaker.play(_pcm(1, 10), _RATE)
    stream = streams.outputs[0]
    stream.render(10)

    # 낼 소리 없이 0.05초(50표본)가 지나면 흐름을 멈춥니다. PC의 절전을 막지 않습니다.
    quiet = [stream.render(25), stream.render(25)]
    await speaker.play(_pcm(2, 10), _RATE)

    assert quiet == [bytes(50), None]
    assert stream.is_closed
    assert len(streams.outputs) == 2
    assert streams.outputs[1].render(10) == _pcm(2, 10)


async def test_an_unplugged_device_is_an_error_and_is_reopened_later() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    playing = asyncio.create_task(speaker.play(_pcm(1, 100), _RATE))
    stream = await _started(playing, streams)

    stream.unplug()
    with pytest.raises(AudioDeviceError):
        await asyncio.wait_for(playing, timeout=1.0)
    await speaker.play(_pcm(2, 5), _RATE)

    # 내지 못한 소리는 버리고, 다음 소리는 새로 연 흐름으로 냅니다.
    assert len(streams.outputs) == 2
    assert streams.outputs[1].render(5) == _pcm(2, 5)


async def test_a_device_that_cannot_be_opened_does_not_keep_the_sound() -> None:
    streams = FakeStreams()
    speaker = _speaker(streams)
    streams.is_broken = True

    with pytest.raises(AudioDeviceError):
        await speaker.play(_pcm(1, 5), _RATE)
    streams.is_broken = False
    await speaker.play(_pcm(2, 5), _RATE)

    assert streams.outputs[0].render(10) == _pcm(2, 5) + bytes(10)
