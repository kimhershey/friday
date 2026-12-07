"""
@file test_speech_models.py
@description 호출어와 음성 인식의 모델을 미리 받아 두는 설치 단계를 확인합니다(DEP-INST-01, NF-21).
@module deploy.tests.test_speech_models
"""

from pathlib import Path

import pytest

from deploy.catalog import load_speech_model_needs
from deploy.step import StepStatus, run_steps
from deploy.steps.speech_models import SpeechModelNeed, SpeechModelsStep
from deploy.whisper_models import FasterWhisperModelStore, SpeechModelError


class _FakeStore:
    """
    받아 둔 모델을 적어 두는 가짜 저장소. 인터넷을 쓰지 않습니다.

    @param ready: 이미 받아 둔 모델의 이름
    @param broken: 내려받다 실패하는 모델의 이름
    """

    def __init__(self, ready: set[str] | None = None, broken: set[str] | None = None) -> None:
        self.ready = set(ready or ())
        self._broken = set(broken or ())
        self.downloads: list[tuple[str, Path]] = []

    async def find(self, model: str, cache_dir: Path) -> Path | None:
        return cache_dir / model if model in self.ready else None

    async def download(self, model: str, cache_dir: Path) -> Path:
        self.downloads.append((model, cache_dir))
        if model in self._broken:
            raise SpeechModelError("연결할 수 없습니다")
        self.ready.add(model)
        return cache_dir / model


def _needs(
    tmp_path: Path, wake: str = "small", stt: str = "large-v3-turbo"
) -> list[SpeechModelNeed]:
    return [
        SpeechModelNeed("호출어", wake, tmp_path / "wake-model", "FRIDAY_AGENT_WAKE_MODEL"),
        SpeechModelNeed("음성 인식", stt, tmp_path / "stt-model", "FRIDAY_STT_MODEL"),
    ]


def _step(
    store: _FakeStore, needs: list[SpeechModelNeed], said: list[str] | None = None
) -> SpeechModelsStep:
    lines = [] if said is None else said
    return SpeechModelsStep(store=store, load_needs=lambda: needs, say=lines.append)


async def test_models_already_received_pass(tmp_path: Path) -> None:
    store = _FakeStore(ready={"small", "large-v3-turbo"})

    result = await _step(store, _needs(tmp_path)).check()

    assert result.status is StepStatus.OK
    assert result.detail == "호출어 small, 음성 인식 large-v3-turbo"


async def test_checking_names_the_missing_models_without_downloading(tmp_path: Path) -> None:
    store = _FakeStore(ready={"small"})

    result = await _step(store, _needs(tmp_path)).check()

    assert result.status is StepStatus.ACTION
    assert result.detail == "아직 받지 않은 모델이 있습니다: 음성 인식 large-v3-turbo"
    assert "처음 뜰 때" in result.hints[0]
    assert store.downloads == []


async def test_only_the_missing_models_are_downloaded_to_their_folders(tmp_path: Path) -> None:
    store = _FakeStore(ready={"small"})
    said: list[str] = []

    result = await _step(store, _needs(tmp_path), said).apply()

    assert result.status is StepStatus.DONE
    assert result.detail == "내려받았습니다: 음성 인식 large-v3-turbo"
    assert store.downloads == [("large-v3-turbo", tmp_path / "stt-model")]
    # 오래 걸리므로 시작할 때 먼저 알립니다.
    assert said == ["  음성 인식 large-v3-turbo 모델을 내려받습니다. 몇 분 걸릴 수 있습니다."]


async def test_a_failed_download_is_reported_and_the_rest_still_downloads(tmp_path: Path) -> None:
    store = _FakeStore(broken={"small"})

    result = await _step(store, _needs(tmp_path)).apply()

    assert result.status is StepStatus.ACTION
    assert result.detail == "호출어 small 모델을 내려받지 못했습니다: 연결할 수 없습니다"
    assert any("--skip speech-models" in hint for hint in result.hints)
    assert store.ready == {"large-v3-turbo"}


async def test_a_model_given_as_a_folder_is_checked_but_never_downloaded(tmp_path: Path) -> None:
    folder = tmp_path / "my-whisper"
    store = _FakeStore(ready={"large-v3-turbo"})
    step = _step(store, _needs(tmp_path, wake=str(folder)))

    missing = await step.apply()
    folder.mkdir()
    present = await step.check()

    assert missing.status is StepStatus.ACTION
    assert missing.detail == f"FRIDAY_AGENT_WAKE_MODEL의 폴더가 없습니다: {folder}"
    assert present.status is StepStatus.OK
    assert store.downloads == []


async def test_failing_to_download_does_not_block_the_install(tmp_path: Path) -> None:
    step = _step(_FakeStore(broken={"small", "large-v3-turbo"}), _needs(tmp_path))

    reports = await run_steps([step], apply=True)

    assert reports[0].optional
    assert not reports[0].blocks


def test_the_needs_follow_the_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FRIDAY_AGENT_WAKE_MODEL", "base")
    monkeypatch.setenv("FRIDAY_AGENT_WAKE_MODEL_CACHE_DIR", str(tmp_path / "wake"))
    monkeypatch.setenv("FRIDAY_STT_MODEL", "medium")
    monkeypatch.setenv("FRIDAY_STT_MODEL_CACHE_DIR", str(tmp_path / "stt"))

    needs = load_speech_model_needs()

    assert [(need.label, need.model, need.cache_dir) for need in needs] == [
        ("호출어", "base", tmp_path / "wake"),
        ("음성 인식", "medium", tmp_path / "stt"),
    ]


async def test_the_real_store_finds_nothing_in_an_empty_folder(tmp_path: Path) -> None:
    store = FasterWhisperModelStore()
    (tmp_path / "empty").mkdir()

    # 받아 둔 것이 없으면 인터넷을 쓰지 않고 없다고 답합니다.
    assert await store.find("small", tmp_path / "no-such-folder") is None
    assert await store.find("small", tmp_path / "empty") is None
