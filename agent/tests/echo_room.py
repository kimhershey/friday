"""
@file echo_room.py
@description 소리(HST-AUD-03) — 반향 제거의 시험이 쓰는 가짜 방입니다. 스피커의 소리가 늦게, 울려서 마이크로 돌아옵니다.
@module agent.tests.echo_room

실제 장치의 스레드가 하는 일을 시간 순서대로 흉내 냅니다. 스피커의 흐름은 정해 둔 길이의 토막을 가져가고,
그 소리는 장치의 늦어짐과 방의 울림을 지나 마이크의 토막에 섞여 들어옵니다.
"""

from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from agent.audio.sound_streams import SoundSystem
from agent.tests.sound_fakes import FakeStreams

MIC_RATE = 16000
MIC_FRAME = 512

type Wave = npt.NDArray[np.float64]


def to_pcm(samples: Wave) -> bytes:
    """-1~1의 소리를 16비트 PCM으로 바꿉니다."""
    return np.clip(samples * 32767, -32768, 32767).astype("<i2").tobytes()


def from_pcm(audio: bytes) -> Wave:
    """16비트 PCM을 -1~1의 소리로 바꿉니다."""
    return np.frombuffer(audio, dtype="<i2").astype(np.float64) / 32768


def change_rate(samples: Wave, from_rate: int, to_rate: int) -> Wave:
    """시험용 소리의 표본 주파수를 한 번에 바꿉니다(양옆의 표본 사이를 곧게 이음)."""
    if from_rate == to_rate:
        return samples
    count = int(len(samples) * to_rate / from_rate)
    positions = np.arange(count) * from_rate / to_rate
    changed: Wave = np.asarray(np.interp(positions, np.arange(len(samples)), samples))
    return changed


def level_db(samples: Wave) -> float:
    """소리의 크기(dB)."""
    return float(10 * np.log10(np.mean(samples**2) + 1e-12))


@dataclass
class Playback:
    """
    스피커 흐름 하나가 낼 소리.

    @param start_seconds: 흐름을 여는 때
    @param sample_rate: 흐름의 표본 주파수(Hz)
    @param block_samples: 장치가 한 번에 가져가는 표본 수
    @param samples: 낼 소리(-1~1). 다 내면 흐름을 멈춥니다.
    """

    start_seconds: float
    sample_rate: int
    block_samples: int
    samples: Wave
    position: int = field(default=0, init=False)

    def render(self, count: int) -> bytes | None:
        """장치가 가져갈 소리를 내줍니다. 다 냈으면 None"""
        if self.position >= len(self.samples):
            return None
        chunk = self.samples[self.position : self.position + count]
        self.position += count
        return to_pcm(np.concatenate([chunk, np.zeros(count - len(chunk))]))


@dataclass(frozen=True)
class Room:
    """
    스피커에서 마이크로 돌아오는 길.

    @param output_delay_seconds: 스피커 장치가 소리를 받아 내기까지의 늦어짐
    @param input_delay_seconds: 마이크 장치가 소리를 받아 넘기기까지의 늦어짐
    @param echo_gain: 마이크에 들어오는 스피커 소리의 크기
    @param reverb_seconds: 방의 울림이 잦아드는 길이
    """

    output_delay_seconds: float = 0.06
    input_delay_seconds: float = 0.04
    echo_gain: float = 0.5
    reverb_seconds: float = 0.12

    def _response(self) -> Wave:
        """스피커의 소리 하나가 마이크에 어떻게 퍼져 들어오는지."""
        rng = np.random.default_rng(11)
        tail = int(self.reverb_seconds * MIC_RATE)
        response = rng.standard_normal(tail) * np.exp(-np.arange(tail) / (0.03 * MIC_RATE))
        response[0] = 1.0
        scaled: Wave = np.asarray(response * self.echo_gain / np.sqrt(np.sum(response**2)))
        return scaled

    def run(
        self,
        streams: SoundSystem,
        inner: FakeStreams,
        *,
        seconds: float,
        playbacks: list[Playback],
        voice: Wave | None = None,
    ) -> tuple[Wave, Wave]:
        """
        정해 둔 시간 동안 스피커와 마이크의 흐름을 돌립니다.

        @param streams: 시험할 소리 흐름(가짜 흐름을 감싼 것)
        @param inner: 그 아래의 가짜 흐름
        @param seconds: 돌릴 시간
        @param playbacks: 스피커 흐름들이 낼 소리
        @param voice: 사용자가 마이크에 대고 하는 말(16kHz). 없으면 조용함
        @returns: 마이크에 들어온 소리와, 반향 제거를 지나 넘어온 소리
        """
        total = int(seconds * MIC_RATE)
        # 1) 방 안에 실제로 난 소리를 미리 만듭니다: 스피커의 소리가 늦게, 울려서 나고 사용자의 말이 섞입니다.
        played = np.zeros(total)
        for playback in playbacks:
            sound = change_rate(playback.samples, playback.sample_rate, MIC_RATE)
            start = int((playback.start_seconds + self.output_delay_seconds) * MIC_RATE)
            end = min(total, start + len(sound))
            played[start:end] += sound[: end - start]
        heard = np.convolve(played, self._response())[:total]
        if voice is not None:
            heard[: len(voice)] += voice[:total]
        heard += np.random.default_rng(5).standard_normal(total) * 0.001
        shift = int(self.input_delay_seconds * MIC_RATE)
        microphone = np.concatenate([np.zeros(shift), heard])[:total]

        # 2) 장치의 스레드가 부르는 차례를 시간 순서로 늘어놓습니다.
        events: list[tuple[float, int, int]] = []
        for index in range(total // MIC_FRAME):
            events.append(((index + 1) * MIC_FRAME / MIC_RATE, -1, index))
        for number, playback in enumerate(playbacks):
            blocks = int(np.ceil(len(playback.samples) / playback.block_samples)) + 1
            for block in range(blocks):
                time = (
                    playback.start_seconds + block * playback.block_samples / playback.sample_rate
                )
                if time < seconds:
                    events.append((time, number, block))
        events.sort()

        # 3) 차례대로 돌립니다. 마이크의 흐름은 처음부터 열려 있고, 스피커의 흐름은 제때 엽니다.
        cleaned: list[bytes] = []
        streams.open_input(sample_rate=MIC_RATE, frame_samples=MIC_FRAME, on_audio=cleaned.append)
        opened: dict[int, int] = {}
        for _time, number, index in events:
            if number < 0:
                chunk = microphone[index * MIC_FRAME : (index + 1) * MIC_FRAME]
                inner.inputs[0].capture(to_pcm(chunk))
                continue
            playback = playbacks[number]
            if number not in opened:
                streams.open_output(sample_rate=playback.sample_rate, on_render=playback.render)
                opened[number] = len(inner.outputs) - 1
            output = inner.outputs[opened[number]]
            if output.is_active:
                output.render(playback.block_samples)
        return microphone[: len(cleaned) * MIC_FRAME], from_pcm(b"".join(cleaned))
