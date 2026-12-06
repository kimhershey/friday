"""
@file test_ducking_state_file.py
@description 낮춰 둔 음량을 적어 두는 파일의 테스트입니다(VR-17).
@module agent.tests.test_ducking_state_file
"""

import json
from pathlib import Path

from agent.audio.ducking_state_file import DuckingStateFile
from agent.audio.sound_ducking import DuckedVolume


def test_saved_volumes_are_read_back(tmp_path: Path) -> None:
    path = tmp_path / "state" / "ducked.json"
    volumes = {
        "음악 프로그램": DuckedVolume(original=0.8, lowered=0.24, at=1000.5),
        "video": DuckedVolume(original=1.0, lowered=0.3, at=2000.0),
    }

    DuckingStateFile(path).save(volumes)

    assert DuckingStateFile(path).load() == volumes
    # 옆에 쓰던 파일은 남지 않습니다.
    assert [item.name for item in path.parent.iterdir()] == ["ducked.json"]


def test_saving_nothing_removes_the_file(tmp_path: Path) -> None:
    path = tmp_path / "ducked.json"
    state = DuckingStateFile(path)
    state.save({"music": DuckedVolume(original=0.8, lowered=0.24, at=1.0)})

    state.save({})
    state.save({})

    assert not path.exists()
    assert state.load() == {}


def test_a_missing_or_broken_file_reads_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "ducked.json"
    state = DuckingStateFile(path)

    assert state.load() == {}

    path.write_text("{ 깨진 내용", encoding="utf-8")
    assert state.load() == {}

    path.write_text("[1, 2]", encoding="utf-8")
    assert state.load() == {}


def test_items_of_the_wrong_shape_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "ducked.json"
    raw = {
        "good": {"original": 0.8, "lowered": 0.24, "at": 10},
        "not-an-object": 0.5,
        "missing": {"original": 0.8},
        "text": {"original": "0.8", "lowered": 0.24, "at": 10},
        "flag": {"original": True, "lowered": 0.24, "at": 10},
        "too-loud": {"original": 1.5, "lowered": 0.24, "at": 10},
    }
    path.write_text(json.dumps(raw), encoding="utf-8")

    loaded = DuckingStateFile(path).load()

    assert loaded == {"good": DuckedVolume(original=0.8, lowered=0.24, at=10.0)}
