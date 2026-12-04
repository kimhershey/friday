"""
@file __main__.py
@description 음성 인식 서버(EU-06)의 실행 진입점입니다. 저장소 루트에서 `python -m engines.stt`로 띄웁니다.
@module engines.stt.__main__

주소와 포트(IF-07), 모델과 장치는 환경변수에서 받습니다(규칙 9). 서버는 뜨자마자 상태를 답하고,
모델은 그 뒤에 올립니다. 모델을 올리지 못하면 `/health`가 실패로 답합니다.
"""

import uvicorn

from engines.stt.app import create_app
from engines.stt.faster_whisper_engine import FasterWhisperEngine, WhisperOptions
from shared.config.settings import (
    LoggingSettings,
    SpeechLinkSettings,
    SttEngineSettings,
    VoiceSettings,
)
from shared.logging.setup import configure_logging

# 끝낼 때 받아 적던 요청을 기다리는 시간(초).
_GRACEFUL_SHUTDOWN_SECONDS = 3


def build_engine(settings: SttEngineSettings) -> FasterWhisperEngine:
    """
    설정으로 음성 인식 엔진을 만듭니다. 모델은 아직 올리지 않습니다.

    @param settings: 음성 인식 서버의 설정
    @returns: 음성 인식 엔진
    """
    options = WhisperOptions(
        model=settings.model,
        device=settings.device,
        compute_type=settings.compute_type,
        cache_dir=settings.resolved_model_cache_dir,
        language=settings.language or None,
        beam_size=settings.beam_size,
        hotwords=settings.hotwords or None,
    )
    return FasterWhisperEngine(options)


def main() -> None:
    """설정을 읽고 음성 인식 서버를 띄웁니다."""
    configure_logging("stt", LoggingSettings())
    link = SpeechLinkSettings()
    voice = VoiceSettings()

    app = create_app(
        build_engine(SttEngineSettings()), max_audio_seconds=voice.max_utterance_seconds
    )
    uvicorn.run(
        app,
        host=link.host,
        port=link.stt_port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=_GRACEFUL_SHUTDOWN_SECONDS,
    )


if __name__ == "__main__":
    main()
