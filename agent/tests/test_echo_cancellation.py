"""
@file test_echo_cancellation.py
@description 소리(HST-AUD-03) — 실제 반향 제거 엔진이 가짜 방에서 스피커의 소리를 지우고 사용자의 말은 남기는지 확인합니다.
@module agent.tests.test_echo_cancellation

엔진(WebRTC의 소리 처리 모듈)과 그 앞의 코드(토막 자르기, 표본 주파수 바꾸기, 섞기)는 실제 것이고,
소리 장치와 방만 가짜입니다. 스피커의 소리는 음성 합성기로 만든 한국어 말소리입니다.
"""

import wave
from pathlib import Path

import numpy as np
import pytest

from agent.audio.echo_path import ECHO_FRAME_SAMPLES, EchoPath
from agent.audio.echo_streams import EchoCancellingStreams
from agent.audio.webrtc_echo_engine import build_echo_engine
from agent.tests.echo_room import MIC_RATE, Playback, Room, Wave, change_rate, level_db
from agent.tests.sound_fakes import FakeStreams

_SPEECH_WAV = Path(__file__).parent / "data" / "call-ko-16k.wav"
# 스피커의 소리가 이만큼은 줄어야 합니다(dB). 재 보면 25~35dB 줄어듭니다.
_STEADY_DROP_DB = 18.0
_EARLY_DROP_DB = 12.0


def _speech(seconds: float, rate: int, gain: float = 0.8) -> Wave:
    """말소리를 이어 붙여 정한 길이로 만듭니다."""
    with wave.open(str(_SPEECH_WAV)) as source:
        raw = source.readframes(source.getnframes())
    voice = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768
    wanted = int(seconds * MIC_RATE)
    repeated = np.tile(voice, wanted // len(voice) + 1)[:wanted] * gain
    return change_rate(repeated, MIC_RATE, rate)


def _alarm(seconds: float, rate: int) -> Wave:
    """끊어 울리는 알람음."""
    time = np.arange(int(seconds * rate)) / rate
    return 0.4 * np.sin(2 * np.pi * 880 * time) * (np.sin(2 * np.pi * 2 * time) > 0)


def _between(samples: Wave, start: float, end: float) -> Wave:
    return samples[int(start * MIC_RATE) : int(end * MIC_RATE)]


def _drop_db(microphone: Wave, cleaned: Wave, start: float, end: float) -> float:
    """그 구간에서 소리가 얼마나 줄었는지(dB)."""
    return level_db(_between(microphone, start, end)) - level_db(_between(cleaned, start, end))


def _streams() -> tuple[FakeStreams, EchoCancellingStreams]:
    engine = build_echo_engine()
    assert engine is not None, "반향 제거 엔진(livekit)을 읽지 못했습니다"
    inner = FakeStreams()
    return inner, EchoCancellingStreams(inner, EchoPath(engine))


def test_the_engine_takes_ten_millisecond_frames() -> None:
    engine = build_echo_engine()
    assert engine is not None
    frame = np.full(ECHO_FRAME_SAMPLES, 1000, dtype="<i2").tobytes()

    engine.render(frame)
    cleaned = engine.capture(frame)

    assert len(cleaned) == len(frame)


@pytest.mark.parametrize(
    ("room", "rate", "block"),
    [
        # 흔한 경우: 24kHz의 음성, 장치가 20ms씩 가져감
        (Room(), 24000, 480),
        # 44.1kHz의 소리, 10ms씩
        (Room(), 44100, 441),
        # 늦어짐이 거의 없는 장치
        (Room(output_delay_seconds=0.01, input_delay_seconds=0.005), 16000, 512),
        # 버퍼가 크고 느린 장치
        (Room(output_delay_seconds=0.15, input_delay_seconds=0.08), 22050, 2048),
    ],
)
def test_the_speakers_sound_is_removed_from_the_microphone(
    room: Room, rate: int, block: int
) -> None:
    inner, streams = _streams()
    playback = Playback(2.0, rate, block, _speech(8, rate))

    microphone, cleaned = room.run(streams, inner, seconds=11, playbacks=[playback])

    assert _drop_db(microphone, cleaned, 2.2, 3.2) > _EARLY_DROP_DB
    assert _drop_db(microphone, cleaned, 5, 10) > _STEADY_DROP_DB


def test_it_still_works_after_the_speaker_stops_and_starts_again() -> None:
    inner, streams = _streams()
    first = Playback(1.0, 24000, 480, _speech(4, 24000))
    second = Playback(9.0, 24000, 480, _speech(5, 24000))

    microphone, cleaned = Room().run(streams, inner, seconds=16, playbacks=[first, second])

    assert _drop_db(microphone, cleaned, 2.5, 5) > _STEADY_DROP_DB
    assert _drop_db(microphone, cleaned, 9.2, 10.2) > _EARLY_DROP_DB
    assert _drop_db(microphone, cleaned, 10.2, 14) > _STEADY_DROP_DB


def test_two_speakers_at_once_are_both_removed() -> None:
    inner, streams = _streams()
    speech = Playback(1.0, 24000, 480, _speech(10, 24000))
    alarm = Playback(4.0, 16000, 512, _alarm(6, 16000))

    microphone, cleaned = Room().run(streams, inner, seconds=12, playbacks=[speech, alarm])

    # 음성과 알람음이 겹쳐 나도 둘 다 지웁니다(알람이 울리는 동안 "일어났어"를 들으려면 필요).
    assert _drop_db(microphone, cleaned, 5.2, 10) > _STEADY_DROP_DB


def test_the_users_voice_passes_when_nothing_plays() -> None:
    inner, streams = _streams()
    voice = np.zeros(8 * MIC_RATE)
    voice[2 * MIC_RATE : 6 * MIC_RATE] = _speech(4, MIC_RATE, 0.5)

    microphone, cleaned = Room().run(streams, inner, seconds=8, playbacks=[], voice=voice)

    assert abs(_drop_db(microphone, cleaned, 2.5, 6)) < 1.5


def test_the_users_voice_survives_while_friday_speaks() -> None:
    inner, streams = _streams()
    playback = Playback(1.0, 24000, 480, _speech(10, 24000))
    voice = np.zeros(12 * MIC_RATE)
    # 스피커의 말과 닮지 않게 거꾸로 돌린 말소리를 사용자의 말로 씁니다.
    voice[6 * MIC_RATE : 9 * MIC_RATE] = _speech(3, MIC_RATE, 0.5)[::-1]

    microphone, cleaned = Room().run(streams, inner, seconds=12, playbacks=[playback], voice=voice)

    # 함께 말하는 동안 남은 소리는 사용자의 말의 크기와 비슷합니다(스피커의 소리만 빠짐).
    voice_level = level_db(_between(voice, 6.2, 9))
    cleaned_level = level_db(_between(cleaned, 6.2, 9))
    assert abs(cleaned_level - voice_level) < 4
    # 사용자의 말이 끝나면 다시 스피커의 소리를 지웁니다.
    assert _drop_db(microphone, cleaned, 9.5, 11) > _STEADY_DROP_DB
