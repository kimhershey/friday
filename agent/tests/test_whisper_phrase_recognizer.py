"""
@file test_whisper_phrase_recognizer.py
@description 호출어를 가리는 인식기가 소리를 모델에 맞게 넘기고 글을 모으는지 가짜 모델로 확인합니다(HST-WAKE-01).
@module agent.tests.test_whisper_phrase_recognizer
"""

import array
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pytest
from numpy.typing import NDArray

from agent.wake.whisper_phrase_recognizer import (
    PhraseModelError,
    PhraseModelOptions,
    WhisperPhraseRecognizer,
)

_OPTIONS = PhraseModelOptions(
    model="small",
    device="cpu",
    compute_type="int8",
    cpu_threads=2,
    cache_dir=None,
    language="ko",
    hint="프라이데이",
)


@dataclass(frozen=True)
class _Segment:
    text: str
    no_speech_prob: float = 0.0


class _Model:
    """받은 것을 적어 두고 정해 둔 도막을 돌려주는 가짜 모델."""

    def __init__(self, *texts: str, no_speech: float = 0.0) -> None:
        self._texts = texts
        self._no_speech = no_speech
        self.heard: list[NDArray[np.float32]] = []
        self.arguments: list[dict[str, object]] = []

    def transcribe(
        self,
        audio: NDArray[np.float32],
        *,
        language: str,
        beam_size: int,
        without_timestamps: bool,
        condition_on_previous_text: bool,
        hotwords: str | None,
    ) -> tuple[Iterable[_Segment], object]:
        self.heard.append(audio)
        self.arguments.append({"language": language, "hotwords": hotwords, "beam_size": beam_size})
        return (_Segment(text, self._no_speech) for text in self._texts), None


def _pcm(*samples: int) -> bytes:
    return array.array("h", samples).tobytes()


def test_audio_is_scaled_and_the_text_is_joined() -> None:
    model = _Model(" 프라이데이,", " 불 켜 줘 ")
    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=lambda _options: model)

    heard = recognizer.transcribe(_pcm(0, 16384, -32768), 16000)

    assert heard.text == "프라이데이, 불 켜 줘"
    assert model.heard[0].dtype == np.float32
    assert model.heard[0].tolist() == [0.0, 0.5, -1.0]
    assert model.arguments == [{"language": "ko", "hotwords": "프라이데이", "beam_size": 1}]


def test_the_model_is_loaded_once() -> None:
    loads: list[str] = []

    def _load(options: PhraseModelOptions) -> _Model:
        loads.append(options.model)
        return _Model("네")

    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=_load)

    recognizer.load()
    recognizer.transcribe(_pcm(1, 2), 16000)
    recognizer.transcribe(_pcm(3, 4), 16000)

    assert loads == ["small"]


def test_empty_audio_is_not_sent_to_the_model() -> None:
    model = _Model("환청")
    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=lambda _options: model)

    heard = recognizer.transcribe(b"", 16000)

    assert heard.text == ""
    assert heard.no_speech_probability == 1.0
    assert model.heard == []


def test_other_sample_rates_are_refused() -> None:
    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=lambda _options: _Model())

    with pytest.raises(ValueError, match="16000"):
        recognizer.transcribe(_pcm(1), 48000)


def test_a_model_that_cannot_be_read_is_reported_plainly() -> None:
    def _load(_options: PhraseModelOptions) -> _Model:
        raise OSError("network unreachable")

    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=_load)

    with pytest.raises(PhraseModelError, match="인터넷"):
        recognizer.load()


def test_a_failed_load_is_not_repeated_for_a_while() -> None:
    now = [100.0]
    attempts: list[float] = []

    def _load(_options: PhraseModelOptions) -> _Model:
        attempts.append(now[0])
        if len(attempts) == 1:
            raise OSError("network unreachable")
        return _Model("프라이데이")

    recognizer = WhisperPhraseRecognizer(
        _OPTIONS, load=_load, retry_seconds=60.0, clock=lambda: now[0]
    )

    with pytest.raises(PhraseModelError):
        recognizer.transcribe(_pcm(1), 16000)
    now[0] = 130.0
    with pytest.raises(PhraseModelError):
        recognizer.transcribe(_pcm(1), 16000)
    now[0] = 161.0
    heard = recognizer.transcribe(_pcm(1), 16000)

    # 말소리마다 내려받기를 되풀이하지 않고, 정해 둔 시간이 지난 뒤에 한 번 더 해 봅니다.
    assert attempts == [100.0, 161.0]
    assert heard.text == "프라이데이"


def test_the_chance_of_no_speech_comes_with_the_text() -> None:
    model = _Model(" 프라이데이", no_speech=0.87)
    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=lambda _options: model)

    heard = recognizer.transcribe(_pcm(1, 2), 16000)

    # 음악처럼 말이 없는 소리에서 호출어를 지어냈는지 가리는 데 씁니다.
    assert heard.text == "프라이데이"
    assert heard.no_speech_probability == pytest.approx(0.87)


def test_a_sound_with_nothing_written_down_counts_as_no_speech() -> None:
    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=lambda _options: _Model())

    heard = recognizer.transcribe(_pcm(1, 2), 16000)

    assert heard.text == ""
    assert heard.no_speech_probability == 1.0


def test_the_wake_word_is_not_told_when_asked_to_write_without_the_hint() -> None:
    model = _Model("오늘 날씨")
    recognizer = WhisperPhraseRecognizer(_OPTIONS, load=lambda _options: model)

    recognizer.transcribe(_pcm(1, 2), 16000)
    recognizer.transcribe(_pcm(1, 2), 16000, with_hint=False)

    assert [arguments["hotwords"] for arguments in model.arguments] == ["프라이데이", None]
