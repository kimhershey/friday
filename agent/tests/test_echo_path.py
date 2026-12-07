"""
@file test_echo_path.py
@description 소리(HST-AUD-03) — 마이크와 스피커의 소리를 반향 제거 엔진에 맞는 꼴로 넘기는지 가짜 엔진으로 확인합니다.
@module agent.tests.test_echo_path
"""

import numpy as np

from agent.audio.echo_path import ECHO_FRAME_SAMPLES, EchoPath
from agent.audio.echo_streams import EchoCancellingStreams
from agent.tests.sound_fakes import FakeEchoEngine, FakeStreams
from agent.voice.assembly import with_echo_cancellation

_FRAME_BYTES = ECHO_FRAME_SAMPLES * 2
_SILENT = bytes(_FRAME_BYTES)


def _pcm(value: int, samples: int) -> bytes:
    """같은 값으로 채운 소리."""
    return np.full(samples, value, dtype="<i2").tobytes()


def _values(frames: list[bytes]) -> list[int]:
    """토막마다의 첫 표본. 어떤 소리가 넘어갔는지 볼 때 씁니다."""
    return [int(np.frombuffer(frame, dtype="<i2")[0]) for frame in frames]


def _path(engine: FakeEchoEngine) -> EchoPath:
    return EchoPath(engine, idle_frames=3, stalled_frames=5)


# ── 마이크 쪽 ───────────────────────────────────────────────


def test_microphone_chunks_come_back_the_same_length_ten_milliseconds_late() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    audio = (np.arange(512 * 4) % 2000).astype("<i2").tobytes()

    cleaned = b"".join(
        path.clean(audio[start : start + 1024]) for start in range(0, len(audio), 1024)
    )

    # 마이크의 토막(512표본)은 10ms(160표본)로 다시 잘려 엔진을 지납니다.
    assert all(len(frame) == _FRAME_BYTES for frame in engine.captured)
    assert len(cleaned) == len(audio)
    assert cleaned[:_FRAME_BYTES] == _SILENT
    assert cleaned[_FRAME_BYTES:] == audio[: len(audio) - _FRAME_BYTES]


def test_silence_stands_in_for_the_speaker_while_nothing_plays() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)

    path.clean(_pcm(5, ECHO_FRAME_SAMPLES * 4))

    # 스피커가 조용해도 엔진은 스피커 쪽의 토막을 마이크와 같은 빠르기로 받습니다.
    assert engine.rendered == [_SILENT] * 4
    assert len(engine.captured) == 4


def test_a_reopened_microphone_starts_clean() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    path.clean(_pcm(9, 100))

    path.reset_capture()
    cleaned = path.clean(_pcm(7, ECHO_FRAME_SAMPLES * 2))

    # 앞 흐름에서 남은 100표본이 새 흐름의 소리에 섞이지 않습니다.
    assert _values(engine.captured) == [7, 7]
    assert cleaned == _SILENT + _pcm(7, ECHO_FRAME_SAMPLES)


# ── 스피커 쪽 ───────────────────────────────────────────────


def test_what_the_speaker_plays_reaches_the_engine_in_frames() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    tap = path.open_playback(16000)

    tap.push(_pcm(1000, 100))
    assert engine.rendered == []
    tap.push(_pcm(1000, 300))

    # 400표본이 10ms 두 토막이 되고, 남은 80표본은 다음 소리를 기다립니다.
    assert _values(engine.rendered) == [1000, 1000]


def test_no_silence_is_added_while_the_speaker_plays() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    tap = path.open_playback(16000)

    for _ in range(4):
        tap.push(_pcm(1000, ECHO_FRAME_SAMPLES))
        path.clean(_pcm(5, ECHO_FRAME_SAMPLES))
    assert _values(engine.rendered) == [1000] * 4

    # 스피커가 멈추고 조금 지나면 다시 조용한 토막을 대신 넘깁니다.
    for _ in range(5):
        path.clean(_pcm(5, ECHO_FRAME_SAMPLES))
    assert _values(engine.rendered) == [1000] * 4 + [0, 0, 0]


def test_another_rate_is_changed_to_the_microphone_rate() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    tap = path.open_playback(24000)

    for _ in range(10):
        tap.push(_pcm(1000, 240))
        path.clean(_pcm(5, ECHO_FRAME_SAMPLES))

    # 24kHz의 0.1초는 16kHz의 10ms 토막 열 개쯤입니다.
    assert 9 <= len(engine.rendered) <= 10
    assert all(len(frame) == _FRAME_BYTES for frame in engine.rendered)


def test_two_speakers_are_mixed_into_one_sound() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    speech = path.open_playback(16000)
    alarm = path.open_playback(16000)

    speech.push(_pcm(1000, ECHO_FRAME_SAMPLES))
    alarm.push(_pcm(300, ECHO_FRAME_SAMPLES))
    speech.push(_pcm(1000, ECHO_FRAME_SAMPLES))
    alarm.push(_pcm(300, ECHO_FRAME_SAMPLES))
    speech.push(_pcm(1000, ECHO_FRAME_SAMPLES))

    # 먼저 소리를 낸 스피커가 박자를 맞추고, 다른 스피커의 소리는 거기에 섞여 들어갑니다.
    assert _values(engine.rendered) == [1000, 1300, 1300]


def test_the_other_speaker_takes_over_when_the_first_one_stops() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    speech = path.open_playback(16000)
    alarm = path.open_playback(16000)
    speech.push(_pcm(1000, ECHO_FRAME_SAMPLES))
    alarm.push(_pcm(300, ECHO_FRAME_SAMPLES))

    speech.close()
    alarm.push(_pcm(300, ECHO_FRAME_SAMPLES))
    speech.push(_pcm(1000, ECHO_FRAME_SAMPLES))

    # 멈춘 스피커의 소리는 더 받지 않고, 들고 있던 지난 소리는 버립니다.
    assert _values(engine.rendered) == [1000, 300]


def test_a_silent_speaker_gives_way_to_one_that_plays() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    stale = path.open_playback(16000)
    stale.push(_pcm(1000, ECHO_FRAME_SAMPLES))
    # 닫히지 않은 채 소리가 끊긴 스피커(장치가 사라진 경우)
    for _ in range(5):
        path.clean(_pcm(5, ECHO_FRAME_SAMPLES))
    engine.rendered.clear()

    alarm = path.open_playback(16000)
    alarm.push(_pcm(300, ECHO_FRAME_SAMPLES))

    assert _values(engine.rendered) == [300]


def test_speaker_sound_is_dropped_while_the_microphone_is_stopped() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    tap = path.open_playback(16000)

    for _ in range(20):
        tap.push(_pcm(1000, ECHO_FRAME_SAMPLES))
    # 마이크가 멈춰 있으면 엔진에 스피커의 소리만 쌓이지 않게 합니다.
    assert len(engine.rendered) == 5

    path.clean(_pcm(5, ECHO_FRAME_SAMPLES))
    tap.push(_pcm(1000, ECHO_FRAME_SAMPLES))
    assert len(engine.rendered) == 6


def test_a_broken_engine_leaves_the_microphone_as_it_is() -> None:
    engine = FakeEchoEngine()
    path = _path(engine)
    tap = path.open_playback(16000)
    audio = _pcm(5, 512)
    path.clean(audio)

    engine.is_broken = True
    assert path.clean(audio) == audio
    engine.is_broken = False
    calls = len(engine.captured)
    tap.push(_pcm(1000, ECHO_FRAME_SAMPLES))

    # 한 번 말썽이면 그 뒤로는 엔진을 부르지 않고 마이크의 소리를 그대로 씁니다.
    assert path.clean(audio) == audio
    assert len(engine.captured) == calls
    assert _values(engine.rendered).count(1000) == 0


# ── 소리 흐름에 끼우기 ──────────────────────────────────────


def test_streams_clean_the_microphone_and_report_what_plays() -> None:
    engine = FakeEchoEngine()
    inner = FakeStreams()
    streams = EchoCancellingStreams(inner, _path(engine))
    heard: list[bytes] = []
    queue = [_pcm(1000, ECHO_FRAME_SAMPLES), _pcm(1000, ECHO_FRAME_SAMPLES), None]

    streams.open_input(sample_rate=16000, frame_samples=512, on_audio=heard.append)
    output = streams.open_output(sample_rate=16000, on_render=lambda _count: queue.pop(0))
    inner.inputs[0].capture(_pcm(5, 512))
    first = inner.outputs[0].render(ECHO_FRAME_SAMPLES)
    inner.outputs[0].render(ECHO_FRAME_SAMPLES)

    # 스피커로 나가는 소리는 바뀌지 않고, 엔진에도 같은 소리가 갑니다.
    assert first == _pcm(1000, ECHO_FRAME_SAMPLES)
    assert _values(engine.rendered)[-2:] == [1000, 1000]
    # 마이크의 토막은 엔진을 지나 같은 길이로 넘어옵니다.
    assert [len(chunk) for chunk in heard] == [1024]
    assert len(engine.captured) == 3

    # 낼 소리가 없어 흐름이 멈추면 더 알리지 않습니다.
    assert inner.outputs[0].render(ECHO_FRAME_SAMPLES) is None
    output.close()
    assert inner.outputs[0].is_closed


def test_streams_pass_device_choices_through() -> None:
    inner = FakeStreams()
    streams = EchoCancellingStreams(inner, _path(FakeEchoEngine()))

    streams.select(input_device="마이크", output_device="스피커")

    assert (inner.input_device, inner.output_device) == ("마이크", "스피커")
    assert (streams.input_device, streams.output_device) == ("마이크", "스피커")
    assert streams.list_devices() == inner.names


def test_a_microphone_at_another_rate_is_left_alone() -> None:
    engine = FakeEchoEngine()
    inner = FakeStreams()
    streams = EchoCancellingStreams(inner, _path(engine))
    heard: list[bytes] = []

    streams.open_input(sample_rate=48000, frame_samples=480, on_audio=heard.append)
    inner.inputs[0].capture(_pcm(5, 480))

    assert heard == [_pcm(5, 480)]
    assert engine.captured == []


def test_echo_cancellation_is_added_only_when_wanted_and_available() -> None:
    inner = FakeStreams()

    off = with_echo_cancellation(inner, is_enabled=False, build_engine=FakeEchoEngine)
    missing = with_echo_cancellation(inner, is_enabled=True, build_engine=lambda: None)
    on = with_echo_cancellation(inner, is_enabled=True, build_engine=FakeEchoEngine)

    assert off is inner
    assert missing is inner
    assert isinstance(on, EchoCancellingStreams)
