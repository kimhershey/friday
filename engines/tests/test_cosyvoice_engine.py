"""
@file test_cosyvoice_engine.py
@description CosyVoice 엔진이 작업자 프로세스를 띄워 문장을 소리로 바꾸고, 작업자가 죽거나 붙들려도 다음 문장을 다루는지 확인합니다.
@module engines.tests.test_cosyvoice_engine

진짜 작업자 파일을 지금의 Python으로 띄우고, CosyVoice 자리에는 가짜 저장소를 둡니다.
"""

import json
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from engines.runtime import EngineLoadError, EngineRunError
from engines.tests.cosyvoice_fakes import (
    FAKE_SAMPLE_RATE,
    TEXT_THAT_FAILS,
    TEXT_THAT_HANGS,
    TEXT_THAT_KILLS,
    FakeCosyVoice,
    expected_audio,
    make_fake_cosyvoice,
)
from engines.tts.__main__ import build_engine
from engines.tts.cosyvoice_engine import CosyVoiceEngine, CosyVoiceOptions
from engines.tts.cosyvoice_worker import SPEAKER_ID
from shared.config.settings import TtsEngineSettings
from shared.storage.keys import InvalidStorageKeyError
from shared.storage.local_file_storage import LocalFileStorage


@pytest.fixture
def fake(tmp_path: Path) -> FakeCosyVoice:
    return make_fake_cosyvoice(tmp_path)


def _options(fake: FakeCosyVoice) -> CosyVoiceOptions:
    return CosyVoiceOptions(
        python=Path(sys.executable),
        repo_dir=fake.repo_dir,
        model_dir=fake.model_dir,
        reference_audio=fake.reference_audio,
        reference_text=fake.reference_text,
        speed=1.1,
        start_timeout_seconds=30,
        request_timeout_seconds=30,
    )


@pytest.fixture
def engine(fake: FakeCosyVoice) -> Iterator[CosyVoiceEngine]:
    made = CosyVoiceEngine(_options(fake))
    yield made
    made.close()


def test_a_sentence_becomes_sound_in_the_reference_voice(
    engine: CosyVoiceEngine, fake: FakeCosyVoice
) -> None:
    engine.load()

    result = engine.synthesize("안녕하세요", 1.0)

    # 모델이 낸 조각들을 이어 16비트 정수로 받습니다. 라이브러리가 표준 출력에 찍는 글은 섞이지 않습니다.
    assert result.sample_rate == FAKE_SAMPLE_RATE
    assert result.audio == expected_audio("안녕하세요")
    # 기준 음성은 올릴 때 한 번 등록합니다.
    registered = json.loads(fake.registered_path.read_text(encoding="utf-8"))
    assert registered == {
        "text": "안녕하세요, 프라이데이입니다.",
        "wav": str(fake.reference_audio),
        "id": SPEAKER_ID,
        "fp16": False,
    }


def test_sentences_are_answered_one_after_another(engine: CosyVoiceEngine) -> None:
    engine.load()

    first = engine.synthesize("네", 1.0)
    second = engine.synthesize("알겠습니다", 1.0)

    assert first.audio == expected_audio("네")
    assert second.audio == expected_audio("알겠습니다")


def test_half_precision_is_passed_to_the_model(fake: FakeCosyVoice) -> None:
    engine = CosyVoiceEngine(replace(_options(fake), fp16=True))

    engine.load()
    engine.close()

    assert json.loads(fake.registered_path.read_text(encoding="utf-8"))["fp16"] is True


def test_the_chosen_speed_multiplies_the_configured_speed(
    engine: CosyVoiceEngine, fake: FakeCosyVoice
) -> None:
    engine.load()

    engine.synthesize("네", 1.0)
    engine.synthesize("천천히", 0.8)

    # 설정한 보통 빠르기(1.1)에 사용자가 고른 빠르기를 곱해 모델에 넘깁니다(VR-14).
    speeds = [float(line) for line in (fake.model_dir / "speeds.txt").read_text().split()]
    assert speeds == pytest.approx([1.1, 0.88])


def test_a_sentence_the_model_cannot_speak_fails_alone(engine: CosyVoiceEngine) -> None:
    engine.load()

    with pytest.raises(EngineRunError) as caught:
        engine.synthesize(TEXT_THAT_FAILS, 1.0)
    after = engine.synthesize("네", 1.0)

    # 까닭은 종류만 전합니다. 작업자는 그대로 살아 다음 문장을 다룹니다.
    assert "RuntimeError" in str(caught.value)
    assert "secret" not in str(caught.value)
    assert after.audio == expected_audio("네")


def test_a_worker_that_dies_is_started_again_for_the_next_sentence(engine: CosyVoiceEngine) -> None:
    engine.load()

    with pytest.raises(EngineRunError):
        engine.synthesize(TEXT_THAT_KILLS, 1.0)
    after = engine.synthesize("다시", 1.0)

    assert after.audio == expected_audio("다시")


def test_a_sentence_that_takes_too_long_is_given_up(fake: FakeCosyVoice) -> None:
    engine = CosyVoiceEngine(replace(_options(fake), request_timeout_seconds=0.5))
    engine.load()

    try:
        with pytest.raises(EngineRunError):
            engine.synthesize(TEXT_THAT_HANGS, 1.0)
        after = engine.synthesize("다시", 1.0)
    finally:
        engine.close()

    # 붙들린 작업자는 끝내고, 다음 문장에서 새로 띄웁니다.
    assert after.audio == expected_audio("다시")


def test_a_model_that_cannot_be_loaded_is_a_load_error(fake: FakeCosyVoice) -> None:
    fake.break_model()
    engine = CosyVoiceEngine(_options(fake))

    with pytest.raises(EngineLoadError) as caught:
        engine.load()

    assert "RuntimeError" in str(caught.value)


def test_missing_settings_are_named(fake: FakeCosyVoice) -> None:
    engine = CosyVoiceEngine(replace(_options(fake), python=None))

    with pytest.raises(EngineLoadError) as caught:
        engine.load()

    assert "FRIDAY_TTS_COSYVOICE_PYTHON" in str(caught.value)


def test_missing_files_are_named_before_the_worker_is_started(fake: FakeCosyVoice) -> None:
    fake.reference_audio.unlink()
    fake.reference_text.unlink()
    engine = CosyVoiceEngine(_options(fake))

    with pytest.raises(EngineLoadError) as caught:
        engine.load()

    assert "기준 음성, 기준 음성의 글" in str(caught.value)


def test_a_python_that_cannot_be_run_is_a_load_error(fake: FakeCosyVoice, tmp_path: Path) -> None:
    not_python = tmp_path / "python"
    not_python.write_text("", encoding="utf-8")
    engine = CosyVoiceEngine(replace(_options(fake), python=not_python))

    with pytest.raises(EngineLoadError):
        engine.load()


def test_closing_ends_the_worker_and_can_be_repeated(fake: FakeCosyVoice) -> None:
    engine = CosyVoiceEngine(_options(fake))
    engine.load()

    engine.close()
    engine.close()

    # 내린 뒤에 온 문장은 작업자를 다시 띄워 다룹니다.
    assert engine.synthesize("네", 1.0).audio == expected_audio("네")
    engine.close()


def test_the_engine_is_built_from_settings_and_storage_keys(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "storage")
    settings = TtsEngineSettings(
        cosyvoice_python=Path("/opt/cosyvoice/bin/python"),
        cosyvoice_repo_dir=Path("/opt/cosyvoice/repo"),
        reference_audio_key="speech/reference/voice.wav",
        reference_text_key="speech/reference/voice.txt",
        _env_file=None,
    )

    engine = build_engine(settings, storage)

    # 기준 음성의 위치는 저장 키에서 풉니다. 설정이 맞는지는 올릴 때 봅니다.
    with pytest.raises(EngineLoadError) as caught:
        engine.load()
    assert "기준 음성" in str(caught.value)


def test_a_reference_key_outside_the_rules_is_refused(tmp_path: Path) -> None:
    settings = TtsEngineSettings(reference_audio_key="../outside.wav", _env_file=None)

    with pytest.raises(InvalidStorageKeyError):
        build_engine(settings, LocalFileStorage(tmp_path))
