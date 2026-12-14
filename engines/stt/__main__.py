"""
@file __main__.py
@description 음성 인식 서버(EU-06)의 실행 진입점입니다. 저장소 루트에서 `python -m engines.stt`로 띄웁니다.
@module engines.stt.__main__

주소와 포트(IF-07), 모델과 장치는 환경변수에서 받습니다(규칙 9). 서버는 뜨자마자 상태를 답하고,
모델은 그 뒤에 올립니다. 모델을 올리지 못하면 0이 아닌 코드로 끝나고, 다시 띄우는 일은 작업 실행기가 합니다.
"""

import logging
import sys

from engines.serve import serve_engine
from engines.stt.app import create_app
from engines.stt.faster_whisper_engine import FasterWhisperEngine, WhisperOptions
from engines.stt.gpu_libraries import choose_device
from shared.config.settings import (
    LoggingSettings,
    SpeechLinkSettings,
    SttEngineSettings,
    VoiceSettings,
)
from shared.logging.setup import configure_logging

logger = logging.getLogger(__name__)


def build_engine(settings: SttEngineSettings) -> FasterWhisperEngine:
    """
    설정으로 음성 인식 엔진을 만듭니다. 모델은 아직 올리지 않습니다.

    @param settings: 음성 인식 서버의 설정
    @returns: 음성 인식 엔진
    """
    # auto일 때 GPU 라이브러리가 없으면 CPU로 돌립니다(없는 채 GPU로 올리면 받아 적다가 죽습니다).
    device, missing = choose_device(settings.device)
    if missing:
        logger.warning(
            "GPU 라이브러리를 찾지 못해 음성 인식을 CPU로 돌립니다: %s", ", ".join(missing)
        )

    options = WhisperOptions(
        model=settings.model,
        device=device,
        compute_type=settings.compute_type,
        cache_dir=settings.resolved_model_cache_dir,
        language=settings.language or None,
        beam_size=settings.beam_size,
        hotwords=settings.hotwords or None,
    )
    return FasterWhisperEngine(options)


def main() -> int:
    """
    설정을 읽고 음성 인식 서버를 띄웁니다.

    @returns: 종료 코드. 모델을 올리지 못했으면 0이 아닙니다.
    """
    configure_logging("stt", LoggingSettings())
    link = SpeechLinkSettings()
    voice = VoiceSettings()

    app = create_app(
        build_engine(SttEngineSettings()), max_audio_seconds=voice.max_utterance_seconds
    )
    return serve_engine(app, host=link.host, port=link.stt_port)


if __name__ == "__main__":
    sys.exit(main())
