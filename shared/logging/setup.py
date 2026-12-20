"""
@file setup.py
@description 로깅(CMN-LOG-01) — 실행 단위마다 같은 형식의 콘솔·파일 로그를 설정합니다.
@module shared.logging.setup
"""

import logging
import sys
from logging.handlers import RotatingFileHandler

from shared.config.settings import LoggingSettings
from shared.logging.redaction import redact_text

_LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(unit)s] %(name)s: %(message)s"


class RedactingFormatter(logging.Formatter):
    """다 만들어진 로그 한 줄(예외 글 포함)에서 비밀 값을 가리는 포매터."""

    def __init__(self, unit_name: str) -> None:
        super().__init__(_LOG_FORMAT)
        self._unit_name = unit_name

    def format(self, record: logging.LogRecord) -> str:
        record.unit = self._unit_name
        return redact_text(super().format(record))


# httpx2와 httpcore2는 모델을 내려받는 라이브러리(huggingface_hub)가 쓰는 같은 계열의 패키지입니다.
_NOISY_LOGGER_NAMES = ("httpx", "httpcore", "httpx2", "httpcore2")


def configure_logging(unit_name: str, settings: LoggingSettings) -> None:
    """
    실행 단위의 로그를 설정합니다. 콘솔과 회전 파일에 같은 형식으로 남깁니다.

    @param unit_name: 로그에 찍을 실행 단위 이름(예: backend, scheduler, agent)
    @param settings: 로그 수준과 파일 위치
    """
    formatter = RedactingFormatter(unit_name)

    # 콘솔 출력. 작업 실행기가 자식 프로세스의 출력을 모을 때도 씁니다.
    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setFormatter(formatter)

    # 파일 출력. 실행 단위마다 파일을 나눕니다.
    log_dir = settings.resolved_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_dir / f"{unit_name}.log",
        maxBytes=settings.max_bytes,
        backupCount=settings.backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    # 이미 붙은 핸들러를 걷어 내 두 번 찍히지 않게 합니다.
    root_logger = logging.getLogger()
    for existing_handler in list(root_logger.handlers):
        root_logger.removeHandler(existing_handler)
        existing_handler.close()

    root_logger.setLevel(settings.level)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    # 요청마다 한 줄씩 찍는 통신 라이브러리는 경고부터 남깁니다(상태 점검이 몇 초마다 돕니다).
    for noisy_logger_name in _NOISY_LOGGER_NAMES:
        logging.getLogger(noisy_logger_name).setLevel(logging.WARNING)
