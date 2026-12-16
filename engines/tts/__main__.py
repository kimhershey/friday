"""
@file __main__.py
@description 음성 합성 서버(EU-07)의 실행 진입점입니다. 저장소 루트에서 `python -m engines.tts`로 띄웁니다.
@module engines.tts.__main__

주소와 포트(IF-07), CosyVoice의 위치와 기준 음성은 환경변수에서 받습니다(규칙 9). CosyVoice를 설정하지 않은
Windows에서는 Windows의 한국어 음성으로 대신 말합니다. 서버는 뜨자마자
상태를 답하고, 모델은 그 뒤에 올립니다. 모델을 올리지 못하면 0이 아닌 코드로 끝나고, 다시 띄우는 일은
작업 실행기가 합니다.
"""

import sys

from engines.serve import serve_engine
from engines.tts.app import create_app
from engines.tts.cosyvoice_engine import CosyVoiceEngine, CosyVoiceOptions
from engines.tts.ports import SynthesisEngine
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

    CosyVoice가 설정되지 않았고 Windows 음성으로 대신하게 되어 있으면 Windows 음성 엔진을 만듭니다.

    @param settings: 음성 합성 서버의 설정
    @param storage: 기준 음성을 둔 저장소. 저장 키를 디스크 위치로 풉니다.
    @returns: 음성 합성 엔진
    @raises InvalidStorageKeyError: 기준 음성의 저장 키가 규칙에 맞지 않을 때
    """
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


def main() -> int:
    """
    설정을 읽고 음성 합성 서버를 띄웁니다.

    @returns: 종료 코드. 모델을 올리지 못했으면 0이 아닙니다.
    """
    configure_logging("tts", LoggingSettings())
    link = SpeechLinkSettings()
    storage = LocalFileStorage(StorageSettings().resolved_root)

    app = create_app(build_engine(TtsEngineSettings(), storage))
    return serve_engine(app, host=link.host, port=link.tts_port)


if __name__ == "__main__":
    sys.exit(main())
