"""
@file sound_streams.py
@description 소리(HST-AUD) — 소리 장치의 흐름을 여는 약속과, sounddevice(PortAudio)로 여는 구현입니다.
@module agent.audio.sound_streams

마이크와 스피커 어댑터는 이 약속만 보고 씁니다. sounddevice는 이 파일에서만 부릅니다(규칙 7).
장치는 이름으로 고릅니다. 이름을 비워 두면 운영체제의 기본 장치를 씁니다.
고른 장치는 그다음에 여는 흐름부터 쓰입니다. 이미 열린 흐름은 연 쪽이 닫고 다시 엽니다.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from agent.audio.ports import AudioDeviceError

logger = logging.getLogger(__name__)

# 소리 장치의 스레드에서 불리는 함수들. 여기서는 오래 걸리는 일을 하지 않습니다.
type CaptureCallback = Callable[[bytes], None]
type RenderCallback = Callable[[int], bytes | None]


class SoundStream(Protocol):
    """열려 있는 소리 흐름 하나."""

    @property
    def is_active(self) -> bool:
        """장치가 아직 소리를 주고받는 중인지. 장치가 뽑히면 False가 됩니다."""
        ...

    def close(self) -> None:
        """흐름을 닫습니다. 여러 번 불러도 됩니다."""
        ...


class SoundStreams(Protocol):
    """소리 흐름을 여는 약속."""

    def open_input(
        self, *, sample_rate: int, frame_samples: int, on_audio: CaptureCallback
    ) -> SoundStream:
        """
        마이크의 흐름을 엽니다.

        @param sample_rate: 표본 주파수(Hz)
        @param frame_samples: 토막 하나의 표본 수
        @param on_audio: 토막(16비트 한 채널 PCM)이 올 때마다 불리는 함수
        @raises AudioDeviceError: 장치를 열지 못했을 때
        """
        ...

    def open_output(self, *, sample_rate: int, on_render: RenderCallback) -> SoundStream:
        """
        스피커의 흐름을 엽니다.

        @param sample_rate: 표본 주파수(Hz)
        @param on_render: 낼 소리가 필요할 때마다 불리는 함수. 표본 수를 받아 그만큼의 PCM을 돌려줍니다.
            None을 돌려주면 흐름을 멈춥니다(더 낼 소리가 없어 장치를 놓아줌).
        @raises AudioDeviceError: 장치를 열지 못했을 때
        """
        ...


@dataclass(frozen=True)
class SoundDeviceNames:
    """
    고를 수 있는 소리 장치의 이름.

    @param inputs: 마이크 장치
    @param outputs: 스피커 장치
    """

    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()


class SoundDevices(Protocol):
    """소리 장치의 목록을 읽고, 쓸 장치를 고르는 약속."""

    @property
    def input_device(self) -> str:
        """지금 고른 마이크 장치의 이름. 빈 글이면 운영체제의 기본 장치."""
        ...

    @property
    def output_device(self) -> str:
        """지금 고른 스피커 장치의 이름. 빈 글이면 운영체제의 기본 장치."""
        ...

    def list_devices(self) -> SoundDeviceNames:
        """
        고를 수 있는 장치의 이름을 읽습니다.

        @returns: 마이크와 스피커 장치의 이름. 그대로 `select`에 넘길 수 있습니다.
        @raises AudioDeviceError: 목록을 읽지 못했을 때
        """
        ...

    def select(self, *, input_device: str | None = None, output_device: str | None = None) -> None:
        """
        쓸 장치를 고릅니다. 그다음에 여는 흐름부터 쓰입니다.

        @param input_device: 마이크 장치의 이름. 빈 글이면 기본 장치, None이면 그대로
        @param output_device: 스피커 장치의 이름. 빈 글이면 기본 장치, None이면 그대로
        """
        ...


class SoundSystem(SoundStreams, SoundDevices, Protocol):
    """소리 흐름을 열고 장치도 고르는 구현 하나가 지키는 약속."""


class _PortAudioStream:
    """sounddevice의 흐름을 감싼 것."""

    def __init__(self, stream: object) -> None:
        self._stream = stream
        self._is_closed = False

    @property
    def is_active(self) -> bool:
        return not self._is_closed and bool(getattr(self._stream, "active", False))

    def close(self) -> None:
        if self._is_closed:
            return
        self._is_closed = True
        try:
            self._stream.close()  # type: ignore[attr-defined]
        except Exception as error:
            # 장치가 이미 사라진 뒤라면 닫다가 오류가 납니다. 닫으려던 것이므로 넘어갑니다.
            logger.debug("소리 흐름을 닫다가 오류가 났습니다: %s", type(error).__name__)


class PortAudioStreams:
    """
    sounddevice(PortAudio)로 소리 흐름을 여는 구현(`SoundStreams`).

    @param input_device: 마이크 장치의 이름(일부만 적어도 됨). 비우면 기본 장치
    @param output_device: 스피커 장치의 이름. 비우면 기본 장치
    """

    def __init__(self, *, input_device: str = "", output_device: str = "") -> None:
        self._input_device = input_device
        self._output_device = output_device
        self._has_failed = False

    @property
    def input_device(self) -> str:
        """지금 고른 마이크 장치의 이름. 빈 글이면 운영체제의 기본 장치."""
        return self._input_device

    @property
    def output_device(self) -> str:
        """지금 고른 스피커 장치의 이름. 빈 글이면 운영체제의 기본 장치."""
        return self._output_device

    def list_devices(self) -> SoundDeviceNames:
        """
        운영체제가 기본으로 쓰는 소리 방식(host API)의 장치를 읽습니다.

        같은 장치가 소리 방식마다 한 번씩 보이므로 기본 방식의 것만 내줍니다. 이름은 PortAudio가
        장치 하나를 가려내는 꼴("장치 이름, 소리 방식")이라 그대로 고를 수 있습니다.
        PortAudio는 처음 읽은 목록을 계속 쓰므로, 뜬 뒤에 꽂은 장치는 보이지 않을 수 있습니다.
        """
        sounddevice = self._library()
        try:
            host = sounddevice.query_hostapis(sounddevice.default.hostapi)
            devices = [sounddevice.query_devices(index) for index in host["devices"]]
        except Exception as error:
            raise AudioDeviceError("소리 장치의 목록을 읽지 못했습니다") from error
        host_name = str(host["name"])
        return SoundDeviceNames(
            inputs=_device_names(devices, "max_input_channels", host_name),
            outputs=_device_names(devices, "max_output_channels", host_name),
        )

    def select(self, *, input_device: str | None = None, output_device: str | None = None) -> None:
        """쓸 장치를 고릅니다. 그다음에 여는 흐름부터 쓰입니다."""
        if input_device is not None:
            self._input_device = input_device
        if output_device is not None:
            self._output_device = output_device

    def open_input(
        self, *, sample_rate: int, frame_samples: int, on_audio: CaptureCallback
    ) -> SoundStream:
        """마이크의 흐름을 엽니다."""

        def _callback(data: object, _frames: int, _time: object, _status: object) -> None:
            on_audio(bytes(data))  # type: ignore[call-overload]

        sounddevice = self._library()
        try:
            stream = sounddevice.RawInputStream(
                samplerate=sample_rate,
                blocksize=frame_samples,
                channels=1,
                dtype="int16",
                device=self._input_device or None,
                callback=_callback,
            )
            stream.start()
        except Exception as error:
            self._has_failed = True
            raise AudioDeviceError("마이크를 열지 못했습니다") from error
        return _PortAudioStream(stream)

    def open_output(self, *, sample_rate: int, on_render: RenderCallback) -> SoundStream:
        """스피커의 흐름을 엽니다."""

        def _callback(data: object, frames: int, _time: object, _status: object) -> None:
            chunk = on_render(frames)
            if chunk is None:
                # 조용한 소리로 채우고 흐름을 멈춥니다.
                data[:] = bytes(len(data))  # type: ignore[index, arg-type]
                raise sounddevice.CallbackStop
            data[:] = chunk  # type: ignore[index]

        sounddevice = self._library()
        try:
            stream = sounddevice.RawOutputStream(
                samplerate=sample_rate,
                channels=1,
                dtype="int16",
                device=self._output_device or None,
                latency="low",
                callback=_callback,
            )
            stream.start()
        except Exception as error:
            self._has_failed = True
            raise AudioDeviceError("스피커를 열지 못했습니다") from error
        return _PortAudioStream(stream)

    def _library(self) -> Any:
        """sounddevice를 읽습니다. 앞서 장치를 열지 못했으면 장치의 목록을 새로 읽게 합니다."""
        try:
            import sounddevice
        except (ImportError, OSError) as error:
            # 소리 장치를 다루는 프로그램(PortAudio)이 없는 PC입니다.
            raise AudioDeviceError("소리 장치를 다루는 프로그램(PortAudio)이 없습니다") from error
        if self._has_failed:
            # PortAudio는 처음 읽은 장치의 목록을 계속 씁니다. 장치가 바뀌었을 수 있으니 다시 읽습니다.
            self._has_failed = False
            try:
                sounddevice._terminate()
                sounddevice._initialize()
            except Exception as error:
                raise AudioDeviceError("소리 장치의 목록을 다시 읽지 못했습니다") from error
        return sounddevice


def _device_names(
    devices: list[dict[str, Any]], channels_key: str, host_name: str
) -> tuple[str, ...]:
    """채널이 있는 장치만 골라 "장치 이름, 소리 방식" 꼴의 이름으로 만듭니다. 같은 이름은 한 번만 넣습니다."""
    names: list[str] = []
    for device in devices:
        if int(device.get(channels_key, 0)) <= 0:
            continue
        name = f"{device['name']}, {host_name}"
        if name not in names:
            names.append(name)
    return tuple(names)


def has_sound_library() -> bool:
    """
    소리 장치를 다루는 프로그램(PortAudio)을 이 PC에서 쓸 수 있는지 봅니다.

    @returns: 쓸 수 있으면 True
    """
    try:
        import sounddevice  # noqa: F401
    except (ImportError, OSError):
        return False
    return True
