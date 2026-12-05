"""
@file test_device_control.py
@description 소리 장치 처리기(HST-AUD)가 상태를 알리고, 장치를 바꾸고, 시험 소리를 내는지 가짜 흐름으로 확인합니다.
@module agent.tests.test_device_control
"""

import array
import asyncio

import pytest

from agent.audio.device_control import AudioDeviceControl, build_test_tone
from agent.audio.sound_streams import SoundDeviceNames
from agent.audio.stream_microphone import StreamMicrophone
from agent.audio.stream_speaker import StreamSpeaker
from agent.control.ports import ControlError
from agent.tests.sound_fakes import FakeStreams
from shared.protocol.host_audio import AudioSelectArguments
from shared.protocol.host_control import ControlErrorCode, NoArguments

_RATE = 16000
_FRAME_SAMPLES = 512
_NAMES = SoundDeviceNames(
    inputs=("마이크 A, MME", "마이크 B, MME"), outputs=("스피커 A, MME", "스피커 B, MME")
)


class _Parts:
    """처리기와 그에 딸린 가짜 장치."""

    def __init__(self) -> None:
        self.streams = FakeStreams()
        self.streams.names = _NAMES
        self.microphone = StreamMicrophone(
            self.streams, sample_rate=_RATE, frame_samples=_FRAME_SAMPLES, stall_seconds=0.05
        )
        self.speaker = StreamSpeaker(self.streams)
        self.test_speaker = StreamSpeaker(self.streams)
        self.control = AudioDeviceControl(
            devices=self.streams,
            microphone=self.microphone,
            speakers=[self.speaker],
            test_speaker=self.test_speaker,
        )

    async def open_microphone(self, *frames: bytes) -> None:
        """마이크를 열고 토막을 받게 합니다."""
        reading = asyncio.create_task(self.microphone.read())
        await asyncio.sleep(0)
        self.streams.inputs[-1].capture(*(frames or (bytes(_FRAME_SAMPLES * 2),)))
        await asyncio.wait_for(reading, timeout=1.0)


def _frame(peak: int) -> bytes:
    """가장 큰 값이 `peak`인 토막 하나."""
    samples = [0] * _FRAME_SAMPLES
    samples[10] = peak
    return array.array("h", samples).tobytes()


async def test_status_lists_devices_and_the_current_choice() -> None:
    parts = _Parts()

    status = await parts.control.status(NoArguments())

    assert status.inputs == list(_NAMES.inputs)
    assert status.outputs == list(_NAMES.outputs)
    # 고른 적이 없으면 운영체제의 기본 장치(빈 글)입니다.
    assert (status.input, status.output) == ("", "")
    assert status.microphone_open is False
    assert status.microphone_level == 0


async def test_status_reports_the_loudest_recent_sound() -> None:
    parts = _Parts()
    await parts.open_microphone(_frame(0), _frame(20000), _frame(300))
    await asyncio.sleep(0)

    status = await parts.control.status(NoArguments())

    assert status.microphone_open is True
    # 가장 큰 토막의 크기가 나옵니다. 조용한 토막보다 뚜렷하게 큽니다.
    assert status.microphone_level > 150


async def test_status_survives_a_device_list_that_cannot_be_read() -> None:
    parts = _Parts()
    parts.streams.is_list_broken = True

    status = await parts.control.status(NoArguments())

    assert status.inputs == []
    assert status.outputs == []


async def test_selecting_a_microphone_reopens_it_at_once() -> None:
    parts = _Parts()
    await parts.open_microphone()
    first_stream = parts.streams.inputs[0]

    status = await parts.control.select(AudioSelectArguments(input="마이크 B, MME"))

    assert status.input == "마이크 B, MME"
    assert first_stream.is_closed is True
    assert parts.streams.opened_input_devices == ["", "마이크 B, MME"]
    assert status.microphone_open is True
    # 듣는 쪽의 읽기는 새 흐름에서 이어집니다.
    reading = asyncio.create_task(parts.microphone.read())
    await asyncio.sleep(0)
    parts.streams.inputs[-1].capture(b"next")
    assert await asyncio.wait_for(reading, timeout=1.0) == b"next"


async def test_a_closed_microphone_is_not_opened_by_selecting() -> None:
    parts = _Parts()

    status = await parts.control.select(AudioSelectArguments(input="마이크 B, MME"))

    assert status.input == "마이크 B, MME"
    assert parts.streams.inputs == []


async def test_a_microphone_that_does_not_open_is_rolled_back() -> None:
    parts = _Parts()
    await parts.open_microphone()
    parts.streams.broken_inputs.add("마이크 B, MME")

    with pytest.raises(ControlError) as raised:
        await parts.control.select(AudioSelectArguments(input="마이크 B, MME"))

    assert raised.value.code is ControlErrorCode.FAILED
    assert parts.streams.input_device == ""
    # 앞의 장치로 다시 열어 계속 듣습니다.
    assert parts.microphone.is_open is True
    assert parts.streams.opened_input_devices == ["", ""]


async def test_an_unknown_device_is_refused() -> None:
    parts = _Parts()

    with pytest.raises(ControlError) as raised:
        await parts.control.select(AudioSelectArguments(output="없는 스피커"))

    assert raised.value.code is ControlErrorCode.INVALID_ARGUMENTS
    assert parts.streams.output_device == ""


async def test_selecting_a_speaker_moves_the_next_sound_to_it() -> None:
    parts = _Parts()
    playing = asyncio.create_task(parts.speaker.play(bytes(3200), _RATE))
    await asyncio.sleep(0)
    old_stream = parts.streams.outputs[0]

    status = await parts.control.select(AudioSelectArguments(output="스피커 B, MME"))
    await asyncio.wait_for(playing, timeout=1.0)

    assert status.output == "스피커 B, MME"
    assert old_stream.is_closed is True
    # 마이크는 건드리지 않습니다.
    assert parts.streams.inputs == []

    # 다음 소리는 새 장치로 엽니다.
    again = asyncio.create_task(parts.speaker.play(bytes(320), _RATE))
    await asyncio.sleep(0)
    parts.streams.outputs[-1].render(160)
    await asyncio.wait_for(again, timeout=1.0)
    assert parts.streams.opened_output_devices == ["", "스피커 B, MME"]


async def test_empty_name_goes_back_to_the_default_device() -> None:
    parts = _Parts()
    await parts.control.select(AudioSelectArguments(input="마이크 A, MME", output="스피커 A, MME"))

    status = await parts.control.select(AudioSelectArguments(input="", output=""))

    assert (status.input, status.output) == ("", "")


async def test_test_tone_is_played_to_the_end() -> None:
    parts = _Parts()
    tone = build_test_tone()

    playing = asyncio.create_task(parts.control.test_tone(NoArguments()))
    await asyncio.sleep(0)
    stream = parts.streams.outputs[-1]
    while not playing.done():
        stream.render(1600)
        await asyncio.sleep(0.006)
    result = await playing

    assert bytes(stream.played[: len(tone.audio)]) == tone.audio
    assert result.seconds == pytest.approx(0.62, abs=0.01)
    assert tone.sample_rate == _RATE


async def test_test_tone_reports_a_speaker_that_cannot_open() -> None:
    parts = _Parts()
    parts.streams.is_broken = True

    with pytest.raises(ControlError) as raised:
        await parts.control.test_tone(NoArguments())

    assert raised.value.code is ControlErrorCode.FAILED
