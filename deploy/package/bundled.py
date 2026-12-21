"""
@file bundled.py
@description 설치 파일 만들기 — 내려받은 PostgreSQL과 llama-server에서 필요한 파일만, 호출어 모델과 내장 음성의 모델은 그대로 런타임 패키지에 옮깁니다.
@module deploy.package.bundled
"""

import shutil
from pathlib import PurePosixPath

from deploy.package.components import (
    CUDA_RUNTIME,
    LLAMA_SERVER,
    POSTGRES,
    TTS_MODEL,
    TTS_MODEL_FOLDER,
    WAKE_MODEL,
)
from deploy.package.context import BuildContext
from deploy.package.download import PackageBuildError, extract, fetch
from deploy.tts_model import install_builtin_voice_model

_DOWNLOADS_FOLDER = "downloads"

# PostgreSQL: 서버, 자료 폴더 만들기, 띄우고 내리기, 백업과 복원, 점검에 쓰는 프로그램만 담습니다.
_POSTGRES_ROOT = "pgsql"
_POSTGRES_PROGRAMS = frozenset(
    {
        "postgres",
        "initdb",
        "pg_ctl",
        "pg_dump",
        "pg_restore",
        "psql",
        "pg_isready",
        "pg_controldata",
        "pg_resetwal",
    }
)
_POSTGRES_KEPT_FOLDERS = frozenset({"bin", "lib", "share"})
# 개발할 때만 쓰는 파일과, 오류 메시지의 번역(메시지는 영어로 둡니다).
_POSTGRES_LIB_LEFT_OUT_SUFFIXES = frozenset({".lib", ".pdb", ".a"})
_POSTGRES_LIB_LEFT_OUT_FOLDERS = frozenset({"pgxs"})
_POSTGRES_SHARE_LEFT_OUT_FOLDERS = frozenset({"locale", "doc", "man"})
_REQUIRED_POSTGRES = ("bin/postgres.exe", "bin/initdb.exe", "bin/pg_ctl.exe", "bin/pg_dump.exe")

_LLAMA_SERVER_PROGRAM = "llama-server.exe"
_LIBRARY_SUFFIX = ".dll"
_PROGRAM_SUFFIX = ".exe"
_LICENSE_PREFIX = "license"
# faster-whisper가 모델의 폴더에서 읽는, 꼭 있어야 하는 파일.
_WAKE_MODEL_WEIGHTS = "model.bin"


def choose_postgres_file(path: PurePosixPath) -> PurePosixPath | None:
    """
    PostgreSQL의 묶음에서 담을 파일을 고릅니다.

    @param path: zip 안의 위치(`pgsql/bin/postgres.exe` 등)
    @returns: 둘 곳(`bin/postgres.exe` 등). 담지 않으면 None
    """
    parts = path.parts
    if len(parts) < 3 or parts[0] != _POSTGRES_ROOT or parts[1] not in _POSTGRES_KEPT_FOLDERS:
        return None
    folder = parts[1]
    suffix = path.suffix.lower()

    if folder == "bin":
        is_library = suffix == _LIBRARY_SUFFIX
        is_wanted_program = suffix == _PROGRAM_SUFFIX and path.stem.lower() in _POSTGRES_PROGRAMS
        if not (is_library or is_wanted_program):
            return None
    is_left_out_library = (
        suffix in _POSTGRES_LIB_LEFT_OUT_SUFFIXES or parts[2] in _POSTGRES_LIB_LEFT_OUT_FOLDERS
    )
    if folder == "lib" and is_left_out_library:
        return None
    if folder == "share" and parts[2] in _POSTGRES_SHARE_LEFT_OUT_FOLDERS:
        return None
    return PurePosixPath(*parts[1:])


def choose_llama_file(path: PurePosixPath) -> PurePosixPath | None:
    """
    llama.cpp의 묶음에서 담을 파일을 고릅니다. 추론 서버, 라이브러리, 라이선스만 담고 폴더는 펴서 둡니다.

    @param path: zip 안의 위치
    @returns: 둘 곳(파일 이름). 담지 않으면 None
    """
    name = path.name
    lowered = name.lower()
    is_library = lowered.endswith(_LIBRARY_SUFFIX)
    is_server = lowered == _LLAMA_SERVER_PROGRAM
    is_license = lowered.startswith(_LICENSE_PREFIX)
    if is_library or is_server or is_license:
        return PurePosixPath(name)
    return None


async def stage_postgres(context: BuildContext) -> None:
    """
    PostgreSQL을 받아 내장 DB에 쓰는 파일만 옮깁니다.

    @param context: 빌드의 환경
    @raises PackageBuildError: 꼭 있어야 하는 프로그램이 묶음에 없을 때
    """
    archive = fetch(POSTGRES, context.work_dir / _DOWNLOADS_FOLDER)
    target = context.layout.postgres
    count = extract(archive, target, choose=choose_postgres_file)

    missing = [name for name in _REQUIRED_POSTGRES if not (target / name).is_file()]
    if missing:
        raise PackageBuildError(f"PostgreSQL의 묶음에 없는 파일이 있습니다: {', '.join(missing)}")
    context.say(f"PostgreSQL {POSTGRES.version}의 파일 {count}개를 옮겼습니다.")


async def stage_llama(context: BuildContext) -> None:
    """
    llama-server와 그것이 쓰는 CUDA 런타임을 받아 옮깁니다.

    @param context: 빌드의 환경
    @raises PackageBuildError: 추론 서버의 실행 파일이 묶음에 없을 때
    """
    downloads = context.work_dir / _DOWNLOADS_FOLDER
    target = context.layout.llama
    count = 0
    for component in (LLAMA_SERVER, CUDA_RUNTIME):
        count += extract(fetch(component, downloads), target, choose=choose_llama_file)

    if not (target / _LLAMA_SERVER_PROGRAM).is_file():
        raise PackageBuildError(f"llama.cpp의 묶음에 {_LLAMA_SERVER_PROGRAM}이 없습니다.")
    context.say(f"llama-server {LLAMA_SERVER.version}의 파일 {count}개를 옮겼습니다.")


async def stage_wake_model(context: BuildContext) -> None:
    """
    호출어를 가리는 Whisper 모델의 파일을 받아 런타임 패키지에 둡니다.

    처음 켰을 때 모델을 내려받는 동안(몇 분) 호출어를 듣지 못하는 일이 없게 합니다.

    @param context: 빌드의 환경
    @raises PackageBuildError: 받지 못했거나 체크섬이 다를 때, 모델의 가중치 파일이 없을 때
    """
    downloads = context.work_dir / _DOWNLOADS_FOLDER / WAKE_MODEL.folder
    target = context.layout.wake_model / WAKE_MODEL.folder
    target.mkdir(parents=True, exist_ok=True)
    # 파일마다 받아 체크섬을 확인한 뒤 모델의 폴더에 옮깁니다.
    for component in WAKE_MODEL.files:
        shutil.copyfile(fetch(component, downloads), target / component.file_name)

    if not (target / _WAKE_MODEL_WEIGHTS).is_file():
        raise PackageBuildError(f"호출어 모델의 {_WAKE_MODEL_WEIGHTS}이 없습니다.")
    context.say(f"호출어 모델 {WAKE_MODEL.name}의 파일 {len(WAKE_MODEL.files)}개를 옮겼습니다.")


async def stage_tts_model(context: BuildContext) -> None:
    """
    내장 음성(Supertonic 3)의 모델을 받아 런타임 패키지에 둡니다.

    설치만 하면 따로 준비하지 않아도 프라이데이가 말하게 합니다.

    @param context: 빌드의 환경
    @raises PackageBuildError: 받지 못했거나 체크섬이 다를 때, 모델 파일이 빠졌을 때
    """
    downloads = context.work_dir / _DOWNLOADS_FOLDER
    target = context.layout.tts_model / TTS_MODEL_FOLDER
    count = install_builtin_voice_model(target, downloads)
    context.say(f"내장 음성의 모델 {TTS_MODEL.name}의 파일 {count}개를 옮겼습니다.")
