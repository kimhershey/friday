"""
@file test_stream_microphone.py
@description 마이크 어댑터(HST-AUD-01)가 토막을 차례로 내주고, 장치가 사라지면 다시 여는지 가짜 흐름으로 확인합니다.
@module agent.tests.test_stream_microphone
"""

import asyncio

import pytest

from agent.audio.ports import AudioDeviceError
from agent.audio.stream_microphone import StreamMicrophone
from agent.tests.sound_fakes import FakeStreams

_RATE = 16000
_FRAME_SAMPLES = 512


def _microphone(streams: FakeStreams, *, stall_seconds: float = 0.05) -> StreamMicrophone:
    return StreamMicrophone(
        streams, sample_rate=_RATE, frame_samples=_FRAME_SAMPLES, stall_seconds=stall_seconds
    )


async def _read_after(microphone: StreamMicrophone, streams: FakeStreams, *frames: bytes) -> bytes:
    """읽기를 걸어 두고, 흐름이 열리면 토막을 넣습니다."""
    reading = asyncio.create_task(microphone.read())
    await asyncio.sleep(0)
    streams.inputs[-1].capture(*frames)
    return await asyncio.wait_for(reading, timeout=1.0)


async def test_frames_come_out_in_order() -> None:
    streams = FakeStreams()
    microphone = _microphone(streams)

    first = await _read_after(microphone, streams, b"a", b"b", b"c")

    assert [first, await microphone.read(), await microphone.read()] == [b"a", b"b", b"c"]
    # 흐름은 한 번만 열고, 정한 표본 주파수와 토막 길이로 엽니다.
    assert len(streams.inputs) == 1
    assert streams.inputs[0].sample_rate == _RATE
    assert streams.frame_samples == _FRAME_SAMPLES
    assert microphone.sample_rate == _RATE


async def test_old_frames_are_dropped_when_nobody_reads() -> None:
    streams = FakeStreams()
    microphone = _microphone(streams)
    await _read_after(microphone, streams, b"first")

    # 2초(62토막)보다 많이 쌓이면 오래된 것부터 버립니다.
    streams.inputs[0].capture(*[bytes([index]) for index in range(100)])
    await asyncio.sleep(0)

    assert await microphone.read() == bytes([38])


async def test_a_silent_device_is_reopened_on_the_next_read() -> None:
    streams = FakeStreams()
    microphone = _microphone(streams)
    await _read_after(microphone, streams, b"a")

    # 토막이 오지 않으면 장치가 사라진 것으로 보고 오류를 냅니다.
    with pytest.raises(AudioDeviceError, match="소리가 오지"):
        await microphone.read()
    again = await _read_after(microphone, streams, b"b")

    assert streams.inputs[0].is_closed
    assert len(streams.inputs) == 2
    assert again == b"b"


async def test_a_device_that_cannot_be_opened_is_an_error() -> None:
    streams = FakeStreams()
    streams.is_broken = True
    microphone = _microphone(streams)

    with pytest.raises(AudioDeviceError):
        await microphone.read()

    # 장치가 돌아오면 다음 읽기에서 열립니다.
    streams.is_broken = False
    assert await _read_after(microphone, streams, b"ok") == b"ok"
