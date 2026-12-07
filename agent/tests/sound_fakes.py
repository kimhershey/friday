"""
@file sound_fakes.py
@description 마이크와 스피커 어댑터의 테스트가 쓰는 가짜 소리 흐름과, 가짜 프로그램 음량입니다.
@module agent.tests.sound_fakes

실제 장치의 스레드가 하는 일(토막을 넘겨주기, 낼 소리를 가져가기)을 테스트가 손으로 합니다.
"""

from collections.abc import Mapping

from agent.audio.ports import AudioDeviceError, ProgramSound
from agent.audio.sound_ducking import DuckedVolume
from agent.audio.sound_streams import (
    CaptureCallback,
    RenderCallback,
    SoundDeviceNames,
    SoundStream,
)


class FakeStream:
    """열려 있는 가짜 흐름 하나."""

    def __init__(self, *, sample_rate: int) -> None:
        self.sample_rate = sample_rate
        self.is_active = True
        self.is_closed = False
        self.on_audio: CaptureCallback | None = None
        self.on_render: RenderCallback | None = None
        self.played = bytearray()

    def close(self) -> None:
        self.is_closed = True
        self.is_active = False

    def capture(self, *frames: bytes) -> None:
        """마이크에서 토막이 온 것으로 합니다."""
        assert self.on_audio is not None
        for frame in frames:
            self.on_audio(frame)

    def render(self, sample_count: int) -> bytes | None:
        """장치가 소리를 가져간 것으로 합니다. 흐름을 멈추라고 하면 멈춥니다."""
        assert self.on_render is not None
        chunk = self.on_render(sample_count)
        if chunk is None:
            self.is_active = False
            return None
        self.played.extend(chunk)
        return chunk

    def unplug(self) -> None:
        """장치가 뽑힌 것으로 합니다."""
        self.is_active = False


class FakeStreams:
    """가짜 흐름을 열어 주고, 연 것을 기억합니다."""

    def __init__(self) -> None:
        self.inputs: list[FakeStream] = []
        self.outputs: list[FakeStream] = []
        self.frame_samples = 0
        self.is_broken = False
        # 장치의 목록과 고른 장치. `broken_inputs`에 든 마이크는 열리지 않습니다.
        self.names = SoundDeviceNames()
        self.input_device = ""
        self.output_device = ""
        self.broken_inputs: set[str] = set()
        self.is_list_broken = False
        self.opened_input_devices: list[str] = []
        self.opened_output_devices: list[str] = []

    def list_devices(self) -> SoundDeviceNames:
        if self.is_list_broken:
            raise AudioDeviceError("시험용 오류")
        return self.names

    def select(self, *, input_device: str | None = None, output_device: str | None = None) -> None:
        if input_device is not None:
            self.input_device = input_device
        if output_device is not None:
            self.output_device = output_device

    def open_input(
        self, *, sample_rate: int, frame_samples: int, on_audio: CaptureCallback
    ) -> SoundStream:
        if self.is_broken or self.input_device in self.broken_inputs:
            raise AudioDeviceError("시험용 오류")
        stream = FakeStream(sample_rate=sample_rate)
        stream.on_audio = on_audio
        self.opened_input_devices.append(self.input_device)
        self.frame_samples = frame_samples
        self.inputs.append(stream)
        return stream

    def open_output(self, *, sample_rate: int, on_render: RenderCallback) -> SoundStream:
        if self.is_broken:
            raise AudioDeviceError("시험용 오류")
        stream = FakeStream(sample_rate=sample_rate)
        stream.on_render = on_render
        self.opened_output_devices.append(self.output_device)
        self.outputs.append(stream)
        return stream


class FakeEchoEngine:
    """받은 토막을 기억하는 가짜 반향 제거 엔진. 마이크의 소리는 그대로 돌려줍니다."""

    def __init__(self) -> None:
        self.rendered: list[bytes] = []
        self.captured: list[bytes] = []
        self.is_broken = False

    def render(self, frame: bytes) -> None:
        if self.is_broken:
            raise RuntimeError("시험용 오류")
        self.rendered.append(frame)

    def capture(self, frame: bytes) -> bytes:
        if self.is_broken:
            raise RuntimeError("시험용 오류")
        self.captured.append(frame)
        return frame


class FakeProgramVolumes:
    """다른 프로그램들의 음량을 흉내 냅니다(VR-17). 이름마다 음량을 주면 모두 소리를 내는 것으로 둡니다."""

    def __init__(self, **programs: float) -> None:
        self.levels: dict[str, float] = dict(programs)
        self.playing: set[str] = set(programs)
        self.writes: list[dict[str, float]] = []
        self.is_broken = False

    def read(self) -> list[ProgramSound]:
        if self.is_broken:
            raise OSError("읽지 못함")
        return [
            ProgramSound(key=key, volume=level, is_playing=key in self.playing)
            for key, level in self.levels.items()
        ]

    def write(self, volumes: Mapping[str, float]) -> None:
        if self.is_broken:
            raise OSError("바꾸지 못함")
        self.writes.append(dict(volumes))
        for key, level in volumes.items():
            if key in self.levels:
                self.levels[key] = level


class FakeDuckingMemory:
    """낮춰 둔 음량을 적어 두는 곳을 흉내 냅니다."""

    def __init__(self, **saved: DuckedVolume) -> None:
        self.saved: dict[str, DuckedVolume] = dict(saved)

    def load(self) -> dict[str, DuckedVolume]:
        return dict(self.saved)

    def save(self, volumes: Mapping[str, DuckedVolume]) -> None:
        self.saved = dict(volumes)
