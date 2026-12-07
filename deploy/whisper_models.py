"""
@file whisper_models.py
@description 설치(DEP-INST-01) — 호출어와 음성 인식이 쓰는 Whisper 모델을 미리 내려받는 어댑터입니다.
@module deploy.whisper_models

호스트 에이전트와 음성 인식 서버는 모델이 없으면 처음 뜰 때 내려받습니다. 설치할 때 같은 폴더에
미리 받아 두면 처음 켰을 때 인터넷 없이 바로 듣습니다. 내려받기는 faster-whisper가 쓰는 길을 그대로
쓰므로, 받아 둔 것을 두 프로그램이 그대로 찾습니다.
"""

import asyncio
from pathlib import Path
from typing import Protocol


class SpeechModelStore(Protocol):
    """Whisper 모델을 찾고 내려받는 약속."""

    async def find(self, model: str, cache_dir: Path) -> Path | None:
        """
        받아 둔 모델을 찾습니다. 인터넷을 쓰지 않습니다.

        @param model: 모델의 이름(small, large-v3-turbo 등)
        @param cache_dir: 내려받은 모델을 두는 폴더
        @returns: 모델이 놓인 폴더. 없으면 None
        """
        ...

    async def download(self, model: str, cache_dir: Path) -> Path:
        """
        모델을 내려받습니다. 이미 받은 파일은 다시 받지 않습니다.

        @param model: 모델의 이름
        @param cache_dir: 내려받은 모델을 두는 폴더
        @returns: 모델이 놓인 폴더
        @raises SpeechModelError: 내려받지 못했을 때
        """
        ...


class SpeechModelError(Exception):
    """모델을 내려받지 못했습니다."""


def _fetch(model: str, cache_dir: Path, *, local_only: bool) -> Path:
    """faster-whisper의 내려받기를 부릅니다. 무거운 라이브러리는 쓸 때만 읽습니다."""
    from faster_whisper.utils import download_model

    path: str = download_model(model, local_files_only=local_only, cache_dir=str(cache_dir))
    return Path(path)


def _find(model: str, cache_dir: Path) -> Path | None:
    """받아 둔 모델을 찾습니다. 폴더가 없으면 라이브러리를 읽지도 않습니다."""
    if not cache_dir.is_dir():
        return None
    try:
        return _fetch(model, cache_dir, local_only=True)
    except Exception:
        # 받아 둔 것이 없거나 덜 받았으면 라이브러리가 오류를 냅니다. 없는 것으로 봅니다.
        return None


def _download(model: str, cache_dir: Path) -> Path:
    """폴더를 만들고 모델을 내려받습니다."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    return _fetch(model, cache_dir, local_only=False)


class FasterWhisperModelStore:
    """faster-whisper의 내려받기로 모델을 찾고 받는 어댑터(`SpeechModelStore`의 구현)."""

    async def find(self, model: str, cache_dir: Path) -> Path | None:
        return await asyncio.to_thread(_find, model, cache_dir)

    async def download(self, model: str, cache_dir: Path) -> Path:
        try:
            return await asyncio.to_thread(_download, model, cache_dir)
        except Exception as error:
            raise SpeechModelError(str(error)) from error
