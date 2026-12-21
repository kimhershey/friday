"""
@file test_voice_model.py
@description 내장 음성(Supertonic 3)의 모델을 받아 두는 설치 단계를 확인합니다(DEP-INST-01).
@module deploy.tests.test_voice_model
"""

import sys
from pathlib import Path

import pytest

from deploy.step import StepStatus, run_steps
from deploy.steps.voice_model import VoiceModelStep
from deploy.tts_model import BuiltinVoiceModelError, DownloadedVoiceModelStore
from shared.config.settings import BUILTIN_TTS_MODEL_FILES, TtsEngineSettings


def _place_model(target: Path) -> None:
    """모델 파일의 이름만 갖춘 폴더를 만듭니다."""
    target.mkdir(parents=True, exist_ok=True)
    for name in BUILTIN_TTS_MODEL_FILES:
        (target / name).write_bytes(b"x")


class _FakeStore:
    """
    모델 파일의 이름만 만들어 두는 가짜 저장소. 인터넷을 쓰지 않습니다.

    @param is_broken: 내려받다 실패하는지
    """

    def __init__(self, *, is_broken: bool = False) -> None:
        self._is_broken = is_broken
        self.downloads: list[Path] = []

    async def download(self, target: Path) -> None:
        self.downloads.append(target)
        if self._is_broken:
            raise BuiltinVoiceModelError("연결할 수 없습니다")
        _place_model(target)


def _settings(folder: Path) -> TtsEngineSettings:
    return TtsEngineSettings(builtin_voice=True, builtin_model_dir=folder, _env_file=None)


def _step(
    store: _FakeStore, settings: TtsEngineSettings, said: list[str] | None = None
) -> VoiceModelStep:
    lines = [] if said is None else said
    return VoiceModelStep(store=store, load_settings=lambda: settings, say=lines.append)


async def test_a_missing_model_is_downloaded_into_the_set_folder(tmp_path: Path) -> None:
    store = _FakeStore()
    said: list[str] = []
    folder = tmp_path / "supertonic-3"
    step = _step(store, _settings(folder), said)

    before = await step.check()
    reports = await run_steps([step], apply=True)

    assert before.status is StepStatus.ACTION
    assert reports[0].result.status is StepStatus.DONE
    assert store.downloads == [folder]
    # 오래 걸리므로 받기 전에 먼저 알립니다.
    assert "내려받습니다" in said[0]
    assert (await step.check()).status is StepStatus.OK


async def test_a_model_already_there_is_not_downloaded_again(tmp_path: Path) -> None:
    store = _FakeStore()
    await store.download(tmp_path)
    store.downloads.clear()

    reports = await run_steps([_step(store, _settings(tmp_path))], apply=True)

    assert reports[0].result.status is StepStatus.OK
    assert store.downloads == []


async def test_checking_only_never_downloads(tmp_path: Path) -> None:
    store = _FakeStore()

    reports = await run_steps([_step(store, _settings(tmp_path / "none"))], apply=False)

    assert reports[0].result.status is StepStatus.ACTION
    assert store.downloads == []


async def test_a_failed_download_tells_what_to_do_and_does_not_block(tmp_path: Path) -> None:
    store = _FakeStore(is_broken=True)

    reports = await run_steps([_step(store, _settings(tmp_path / "none"))], apply=True)

    result = reports[0].result
    assert result.status is StepStatus.ACTION
    assert "연결할 수 없습니다" in result.detail
    assert any("--skip voice-model" in hint for hint in result.hints)
    # 고를 수 있는 단계라 설치는 이어 갑니다.
    assert not reports[0].blocks


async def test_nothing_is_downloaded_when_the_builtin_voice_is_not_used(tmp_path: Path) -> None:
    store = _FakeStore()
    turned_off = TtsEngineSettings(builtin_voice=False, builtin_model_dir=tmp_path, _env_file=None)
    cosyvoice = TtsEngineSettings(
        cosyvoice_python=Path("/opt/cosyvoice/bin/python"),
        cosyvoice_repo_dir=Path("/opt/cosyvoice/repo"),
        builtin_voice=True,
        builtin_model_dir=tmp_path,
        _env_file=None,
    )

    reports = await run_steps([_step(store, turned_off), _step(store, cosyvoice)], apply=True)

    assert [report.result.status for report in reports] == [StepStatus.SKIPPED] * 2
    assert store.downloads == []


async def test_an_install_without_the_downloader_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 설치 파일로 설치한 프라이데이에는 내려받는 도구(deploy.package)가 없습니다.
    monkeypatch.setitem(sys.modules, "deploy.package.download", None)
    store = DownloadedVoiceModelStore(tmp_path / "downloads")

    with pytest.raises(BuiltinVoiceModelError, match="내려받는 도구가 없습니다"):
        await store.download(tmp_path / "model")

    assert not (tmp_path / "model").exists()
