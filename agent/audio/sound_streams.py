"""
@file sound_streams.py
@description 소리(HST-AUD) — 소리 장치의 흐름을 여는 약속과, sounddevice(PortAudio)로 여는 구현입니다.
@module agent.audio.sound_streams

마이크와 스피커 어댑터는 이 약속만 보고 씁니다. sounddevice는 이 파일에서만 부릅니다(규칙 7).
장치는 이름으로 고릅니다. 이름을 비워 두면 운영체제의 기본 장치를 씁니다.
"""

import logging
from collections.abc import Callable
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
        self._input_device = input_device or None
        self._output_device = output_device or None
        self._has_failed = False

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
                device=self._input_device,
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
                device=self._output_device,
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
