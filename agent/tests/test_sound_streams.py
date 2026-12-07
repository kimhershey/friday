"""
@file test_sound_streams.py
@description PortAudio 구현(HST-AUD)이 장치의 목록을 읽고 고른 장치로 흐름을 여는지, 가짜 sounddevice로 확인합니다.
@module agent.tests.test_sound_streams
"""

import sys
import types
from typing import Any

import pytest

from agent.audio.ports import AudioDeviceError
from agent.audio.sound_streams import PortAudioStreams

_DEVICES = [
    {"name": "마이크 (USB)", "max_input_channels": 1, "max_output_channels": 0},
    {"name": "스피커 (Realtek)", "max_input_channels": 0, "max_output_channels": 2},
    {"name": "헤드셋", "max_input_channels": 1, "max_output_channels": 2},
    # 다른 소리 방식(host API)으로 보이는 같은 장치. 기본 방식의 목록에는 들지 않습니다.
    {"name": "마이크 (USB)", "max_input_channels": 1, "max_output_channels": 0},
]


class _FakeStream:
    def __init__(self, **options: Any) -> None:
        self.options = options
        self.active = False

    def start(self) -> None:
        self.active = True

    def close(self) -> None:
        self.active = False


def _fake_library(*, is_broken: bool = False) -> types.ModuleType:
    """sounddevice처럼 답하는 가짜 모듈을 만듭니다."""
    library = types.ModuleType("sounddevice")
    opened: list[_FakeStream] = []

    def _query_hostapis(index: int) -> dict[str, Any]:
        if is_broken:
            raise RuntimeError("no host api")
        assert index == 0
        return {"name": "MME", "devices": [0, 1, 2]}

    def _open(**options: Any) -> _FakeStream:
        stream = _FakeStream(**options)
        opened.append(stream)
        return stream

    library.default = types.SimpleNamespace(hostapi=0)  # type: ignore[attr-defined]
    library.query_hostapis = _query_hostapis  # type: ignore[attr-defined]
    library.query_devices = lambda index: _DEVICES[index]  # type: ignore[attr-defined]
    library.RawInputStream = _open  # type: ignore[attr-defined]
    library.RawOutputStream = _open  # type: ignore[attr-defined]
    library.opened = opened  # type: ignore[attr-defined]
    return library


def test_devices_of_the_default_host_api_are_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sounddevice", _fake_library())

    names = PortAudioStreams().list_devices()

    # 이름에 소리 방식을 붙여, PortAudio가 장치 하나로 가려낼 수 있게 합니다.
    assert names.inputs == ("마이크 (USB), MME", "헤드셋, MME")
    assert names.outputs == ("스피커 (Realtek), MME", "헤드셋, MME")


def test_a_list_that_cannot_be_read_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sounddevice", _fake_library(is_broken=True))

    with pytest.raises(AudioDeviceError):
        PortAudioStreams().list_devices()


def test_streams_open_on_the_selected_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    library = _fake_library()
    monkeypatch.setitem(sys.modules, "sounddevice", library)
    streams = PortAudioStreams(input_device="마이크")

    # 처음에는 설정의 장치와 기본 스피커를 씁니다.
    streams.open_input(sample_rate=16000, frame_samples=512, on_audio=lambda _frame: None)
    streams.open_output(sample_rate=16000, on_render=lambda _count: None)
    assert [stream.options["device"] for stream in library.opened] == ["마이크", None]
    assert (streams.input_device, streams.output_device) == ("마이크", "")

    # 고른 뒤에 여는 흐름은 고른 장치를 씁니다. 빈 글은 기본 장치입니다.
    streams.select(input_device="", output_device="헤드셋, MME")
    streams.open_input(sample_rate=16000, frame_samples=512, on_audio=lambda _frame: None)
    streams.open_output(sample_rate=16000, on_render=lambda _count: None)
    assert [stream.options["device"] for stream in library.opened[2:]] == [None, "헤드셋, MME"]
