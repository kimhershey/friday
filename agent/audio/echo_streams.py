"""
@file echo_streams.py
@description 소리(HST-AUD-03) — 소리 흐름을 여는 구현을 감싸, 마이크의 소리에서 스피커로 낸 소리를 지웁니다.
@module agent.audio.echo_streams

마이크와 스피커 어댑터는 그대로 두고 그 아래의 흐름에 끼웁니다. 프라이데이의 음성, 응답음, 알람음, 시험 소리처럼
이 구현으로 여는 스피커 흐름은 모두 견줄 소리가 됩니다. 장치를 고르는 일은 감싼 구현에 그대로 넘깁니다.
"""

import logging

from agent.audio.echo_path import ECHO_SAMPLE_RATE, EchoPath, PlaybackTap
from agent.audio.sound_streams import (
    CaptureCallback,
    RenderCallback,
    SoundDeviceNames,
    SoundStream,
    SoundSystem,
)

logger = logging.getLogger(__name__)


class _TappedStream:
    """스피커 흐름과 그 꼭지를 함께 닫습니다."""

    def __init__(self, stream: SoundStream, tap: PlaybackTap) -> None:
        self._stream = stream
        self._tap = tap

    @property
    def is_active(self) -> bool:
        return self._stream.is_active

    def close(self) -> None:
        self._tap.close()
        self._stream.close()


class EchoCancellingStreams:
    """반향을 지우는 소리 흐름(`SoundSystem`)."""

    def __init__(self, inner: SoundSystem, path: EchoPath) -> None:
        """
        @param inner: 실제로 장치를 여는 구현
        @param path: 마이크와 스피커의 소리를 반향 제거 엔진에 넘기는 길
        """
        self._inner = inner
        self._path = path

    @property
    def input_device(self) -> str:
        """지금 고른 마이크 장치의 이름."""
        return self._inner.input_device

    @property
    def output_device(self) -> str:
        """지금 고른 스피커 장치의 이름."""
        return self._inner.output_device

    def list_devices(self) -> SoundDeviceNames:
        """고를 수 있는 장치의 이름을 읽습니다."""
        return self._inner.list_devices()

    def select(self, *, input_device: str | None = None, output_device: str | None = None) -> None:
        """쓸 장치를 고릅니다."""
        self._inner.select(input_device=input_device, output_device=output_device)

    def open_input(
        self, *, sample_rate: int, frame_samples: int, on_audio: CaptureCallback
    ) -> SoundStream:
        """마이크의 흐름을 엽니다. 토막은 반향을 지운 뒤에 넘깁니다."""
        if sample_rate != ECHO_SAMPLE_RATE:
            # 반향 제거 엔진이 받는 표본 주파수가 아니면 지우지 않고 그대로 넘깁니다.
            logger.warning("마이크의 표본 주파수(%dHz)에서는 반향을 지우지 않습니다", sample_rate)
            return self._inner.open_input(
                sample_rate=sample_rate, frame_samples=frame_samples, on_audio=on_audio
            )
        path = self._path
        path.reset_capture()

        def _on_audio(audio: bytes) -> None:
            on_audio(path.clean(audio))

        return self._inner.open_input(
            sample_rate=sample_rate, frame_samples=frame_samples, on_audio=_on_audio
        )

    def open_output(self, *, sample_rate: int, on_render: RenderCallback) -> SoundStream:
        """스피커의 흐름을 엽니다. 장치로 넘어가는 소리를 반향 제거 쪽에도 알립니다."""
        tap = self._path.open_playback(sample_rate)

        def _on_render(sample_count: int) -> bytes | None:
            chunk = on_render(sample_count)
            if chunk is None:
                # 낼 소리가 없어 흐름이 멈춥니다.
                tap.close()
                return None
            tap.push(chunk)
            return chunk

        stream = self._inner.open_output(sample_rate=sample_rate, on_render=_on_render)
        return _TappedStream(stream, tap)
