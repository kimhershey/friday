"""
@file tts_model.py
@description 설치(DEP-INST-01) — 내장 음성(Supertonic 3)의 모델을 받아 폴더에 두는 어댑터입니다.
@module deploy.tts_model

설치 파일을 만드는 쪽(`deploy.package`)과 저장소를 받아 그대로 돌리는 설치(`python -m deploy install`)가
같은 길로 받습니다. 받는 주소와 체크섬은 `deploy.package.components`에 한 번만 적습니다.

설치 파일로 설치한 프라이데이에는 `deploy.package`가 담기지 않습니다(빌드할 때만 쓰는 것이라 뺍니다).
이 모듈은 거기서도 불려 오므로, `deploy.package`는 내려받을 때에만 함수 안에서 불러옵니다.
"""

import asyncio
from pathlib import Path, PurePosixPath
from typing import Protocol

from shared.config.settings import BUILTIN_TTS_MODEL_FILES, is_builtin_tts_model

_NO_DOWNLOADER = (
    "이 설치에는 모델을 내려받는 도구가 없습니다. "
    "설치 파일로 설치한 프라이데이는 모델이 함께 담겨 있으니, 설치 파일로 다시 설치하십시오."
)


class BuiltinVoiceModelError(Exception):
    """내장 음성의 모델을 받지 못했습니다."""


def choose_tts_model_file(path: PurePosixPath) -> PurePosixPath | None:
    """
    모델의 묶음에서 담을 파일을 고릅니다. 모델 파일만 담고 폴더는 펴서 둡니다.

    @param path: 묶음 안의 위치
    @returns: 둘 곳(파일 이름). 담지 않으면 None
    """
    if path.name in BUILTIN_TTS_MODEL_FILES:
        return PurePosixPath(path.name)
    return None


def install_builtin_voice_model(target: Path, cache_dir: Path) -> int:
    """
    내장 음성의 모델을 내려받아 체크섬을 확인하고 폴더에 풉니다.

    @param target: 모델 파일을 둘 폴더
    @param cache_dir: 내려받은 묶음을 두는 폴더. 받아 둔 것이 맞으면 다시 받지 않습니다.
    @returns: 둔 파일의 수
    @raises PackageBuildError: 받지 못했거나 체크섬이 다를 때, 모델 파일이 묶음에 빠졌을 때
    @raises ImportError: 내려받는 도구(`deploy.package`)가 없는 설치일 때
    """
    # 내려받는 도구는 런타임 패키지에 담기지 않으므로, 쓸 때에만 불러옵니다.
    from deploy.package.components import TTS_MODEL
    from deploy.package.download import PackageBuildError, extract_tar, fetch

    archive = fetch(TTS_MODEL, cache_dir)
    count = extract_tar(archive, target, choose=choose_tts_model_file)
    if not is_builtin_tts_model(target):
        missing = [name for name in BUILTIN_TTS_MODEL_FILES if not (target / name).is_file()]
        raise PackageBuildError(f"내장 음성의 모델 파일이 묶음에 없습니다: {', '.join(missing)}")
    return count


class BuiltinVoiceModelStore(Protocol):
    """내장 음성의 모델을 받아 두는 약속."""

    async def download(self, target: Path) -> None:
        """
        모델을 내려받아 폴더에 둡니다.

        @param target: 모델 파일을 둘 폴더
        @raises BuiltinVoiceModelError: 내려받지 못했을 때
        """
        ...


class DownloadedVoiceModelStore:
    """
    모델의 묶음을 인터넷에서 받아 푸는 어댑터(`BuiltinVoiceModelStore`의 구현).

    @param cache_dir: 내려받은 묶음을 두는 폴더
    """

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir

    async def download(self, target: Path) -> None:
        await asyncio.to_thread(_download_or_explain, target, self._cache_dir)


def _download_or_explain(target: Path, cache_dir: Path) -> None:
    """
    모델을 내려받고, 실패는 설치 단계가 알아듣는 오류로 바꿉니다.

    @param target: 모델 파일을 둘 폴더
    @param cache_dir: 내려받은 묶음을 두는 폴더
    @raises BuiltinVoiceModelError: 내려받지 못했거나, 내려받는 도구가 없는 설치일 때
    """
    # 1) 내려받는 도구가 있는지 봅니다. 런타임 패키지에는 없습니다.
    try:
        from deploy.package.download import PackageBuildError
    except ImportError as error:
        raise BuiltinVoiceModelError(_NO_DOWNLOADER) from error

    # 2) 받아서 풉니다.
    try:
        install_builtin_voice_model(target, cache_dir)
    except PackageBuildError as error:
        raise BuiltinVoiceModelError(str(error)) from error
