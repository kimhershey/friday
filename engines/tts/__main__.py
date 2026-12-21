"""
@file __main__.py
@description 음성 합성 서버(EU-07)의 실행 진입점입니다. 저장소 루트에서 `python -m engines.tts`로 띄웁니다.
@module engines.tts.__main__

주소와 포트(IF-07), CosyVoice의 위치와 기준 음성은 환경변수에서 받습니다(규칙 9). CosyVoice를 설정하지
않았으면 프라이데이에 내장한 음성(Supertonic 3)으로 말하고, 그 모델도 없는 Windows에서는 Windows의 한국어
음성으로 대신 말합니다. 서버는 뜨자마자
상태를 답하고, 모델은 그 뒤에 올립니다. 모델을 올리지 못하면 0이 아닌 코드로 끝나고, 다시 띄우는 일은
작업 실행기가 합니다.

`python -m engines.tts --check`는 서버를 띄우지 않고, 엔진을 올려 문장 하나를 소리로 만들어 본 뒤 끝납니다.
설치한 PC에서 프라이데이가 말할 수 있는지 확인할 때 씁니다(설치판에서는 `friday-cli.exe engines.tts --check`).
"""

import argparse
import sys
import time
from collections.abc import Callable, Sequence

from engines.runtime import EngineLoadError, EngineRunError
from engines.serve import serve_engine
from engines.tts.app import create_app
from engines.tts.cosyvoice_engine import CosyVoiceEngine, CosyVoiceOptions
from engines.tts.ports import SynthesisEngine
from engines.tts.supertonic_engine import SupertonicEngine, SupertonicOptions
from engines.tts.windows_voice_engine import WindowsVoiceEngine
from shared.config.settings import (
    LoggingSettings,
    SpeechLinkSettings,
    StorageSettings,
    TtsEngineSettings,
)
from shared.logging.setup import configure_logging
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage


def build_engine(settings: TtsEngineSettings, storage: LocalFileStorage) -> SynthesisEngine:
    """
    설정으로 음성 합성 엔진을 만듭니다. 모델은 아직 올리지 않습니다.

    CosyVoice가 설정되지 않았으면 내장 음성 엔진을, 그 모델도 없고 Windows 음성으로 대신하게 되어 있으면
    Windows 음성 엔진을 만듭니다.

    @param settings: 음성 합성 서버의 설정
    @param storage: 기준 음성을 둔 저장소. 저장 키를 디스크 위치로 풉니다.
    @returns: 음성 합성 엔진
    @raises InvalidStorageKeyError: 기준 음성의 저장 키가 규칙에 맞지 않을 때
    """
    builtin_model = settings.builtin_model_path
    if settings.uses_builtin_voice and builtin_model is not None:
        return SupertonicEngine(
            SupertonicOptions(
                model_dir=builtin_model,
                speaker=settings.builtin_speaker,
                speed=settings.speed,
                steps=settings.builtin_steps,
                cpu_threads=settings.builtin_cpu_threads,
            )
        )
    if settings.uses_windows_voice:
        return WindowsVoiceEngine(speed=settings.speed)
    options = CosyVoiceOptions(
        python=settings.cosyvoice_python,
        repo_dir=settings.cosyvoice_repo_dir,
        model_dir=settings.resolved_model_dir,
        # 파일의 위치는 뜰 때마다 저장 키에서 풉니다.
        reference_audio=storage.local_path(StorageKey.parse(settings.reference_audio_key)),
        reference_text=storage.local_path(StorageKey.parse(settings.reference_text_key)),
        speed=settings.speed,
        fp16=settings.fp16,
        start_timeout_seconds=settings.start_timeout_seconds,
        request_timeout_seconds=settings.request_timeout_seconds,
    )
    return CosyVoiceEngine(options)


# 말해 보기에서 소리로 만들어 보는 문장.
CHECK_SENTENCE = "네. 알겠습니다."
_EXIT_FAILED = 1
_PCM_SAMPLE_BYTES = 2


def _say(message: str) -> None:
    """확인의 결과를 한 줄 보입니다."""
    sys.stdout.write(f"{message}\n")
    sys.stdout.flush()


def check_engine(
    settings: TtsEngineSettings,
    storage: LocalFileStorage,
    say: Callable[[str], None] = _say,
) -> int:
    """
    서버를 띄우지 않고, 엔진을 올려 문장 하나를 소리로 만들어 봅니다.

    @param settings: 음성 합성 서버의 설정
    @param storage: 기준 음성을 둔 저장소
    @param say: 결과를 한 줄씩 보이는 함수
    @returns: 종료 코드. 소리를 만들었으면 0
    """
    if not settings.can_speak:
        say("음성 합성 엔진이 없습니다. CosyVoice가 설정되지 않았고 내장 음성의 모델도 없습니다.")
        return _EXIT_FAILED

    # 1) 엔진을 올립니다.
    say(f"엔진: {settings.engine_name}")
    engine = build_engine(settings, storage)
    try:
        started = time.monotonic()
        engine.load()
        loaded = time.monotonic()

        # 2) 문장 하나를 소리로 만들어 봅니다.
        result = engine.synthesize(CHECK_SENTENCE, 1.0)
        finished = time.monotonic()
    except (EngineLoadError, EngineRunError) as error:
        say(f"실패: {error}")
        return _EXIT_FAILED
    finally:
        engine.close()

    seconds = len(result.audio) / _PCM_SAMPLE_BYTES / result.sample_rate
    say(
        f"모델을 올리는 데 {loaded - started:.1f}초, "
        f"{seconds:.1f}초 길이의 소리({result.sample_rate}Hz)를 만드는 데 {finished - loaded:.1f}초 걸렸습니다."
    )
    return 0


def _parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m engines.tts", description="음성 합성 서버")
    parser.add_argument(
        "--check",
        action="store_true",
        help="서버를 띄우지 않고, 엔진을 올려 문장 하나를 소리로 만들어 봅니다",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """
    설정을 읽고 음성 합성 서버를 띄웁니다. `--check`를 주면 말해 보기만 하고 끝납니다.

    @param argv: 명령줄의 인자. 주지 않으면 이 프로세스의 것
    @returns: 종료 코드. 모델을 올리지 못했으면 0이 아닙니다.
    """
    arguments = _parse_arguments(sys.argv[1:] if argv is None else argv)
    configure_logging("tts", LoggingSettings())
    link = SpeechLinkSettings()
    storage = LocalFileStorage(StorageSettings().resolved_root)
    settings = TtsEngineSettings()

    if arguments.check:
        return check_engine(settings, storage)
    app = create_app(build_engine(settings, storage))
    return serve_engine(app, host=link.host, port=link.tts_port)


if __name__ == "__main__":
    sys.exit(main())
