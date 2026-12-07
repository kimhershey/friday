"""
@file test_make_reference_voice.py
@description 기준 음성을 만드는 명령이 소리와 그 글을 Data Storage의 정해진 자리에 쓰는지 확인합니다.
@module engines.tests.test_make_reference_voice

MeloTTS는 이 환경에 없으므로, 소리를 만드는 함수만 가짜로 바꿔 확인합니다.
"""

import ast
import sys
from pathlib import Path

import pytest

from engines.tts import make_reference_voice
from engines.tts.make_reference_voice import DEFAULT_TEXT, main, parse_options, write_reference
from shared.config.settings import StorageSettings, TtsEngineSettings
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage


def _fake_audio(text: str, path: Path) -> None:
    path.write_bytes(b"RIFF" + text.encode())


def test_the_command_runs_on_the_other_python() -> None:
    source = Path(make_reference_voice.__file__).read_text(encoding="utf-8")

    # MeloTTS의 Python은 프라이데이의 것보다 오래됐을 수 있습니다.
    tree = ast.parse(source, feature_version=(3, 9))

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])
    assert imported - set(sys.stdlib_module_names) == {"melo"}


def test_the_voice_and_its_text_land_where_the_tts_server_reads_them(tmp_path: Path) -> None:
    write_reference(tmp_path, "  안녕하세요, 프라이데이입니다.  ", _fake_audio)

    # 음성 합성 서버의 기본 저장 키가 가리키는 바로 그 파일입니다.
    settings = TtsEngineSettings(_env_file=None)
    storage = LocalFileStorage(tmp_path)
    audio = storage.local_path(StorageKey.parse(settings.reference_audio_key))
    text = storage.local_path(StorageKey.parse(settings.reference_text_key))
    assert audio.read_bytes() == "RIFF안녕하세요, 프라이데이입니다.".encode()
    assert text.read_text(encoding="utf-8") == "안녕하세요, 프라이데이입니다.\n"


def test_the_default_storage_root_matches_the_settings() -> None:
    options = parse_options([])

    assert options.storage_root == StorageSettings(_env_file=None).resolved_root
    assert options.text == DEFAULT_TEXT
    assert options.speed == 1.0


def test_an_empty_sentence_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="문장"):
        write_reference(tmp_path, "   ", _fake_audio)


def test_the_text_is_not_written_when_no_sound_was_made(tmp_path: Path) -> None:
    def _silent(_text: str, _path: Path) -> None:
        return None

    with pytest.raises(RuntimeError):
        write_reference(tmp_path, "안녕하세요", _silent)

    # 소리 없이 글만 남으면 서버가 기준 음성이 있는 줄 압니다.
    assert not (tmp_path / "speech" / "reference" / "voice.txt").exists()


def test_running_without_melotts_says_what_to_do(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["--storage-root", str(tmp_path)])

    assert exit_code == 1
    assert "MeloTTS" in capsys.readouterr().err
    assert not (tmp_path / "speech" / "reference" / "voice.txt").exists()
