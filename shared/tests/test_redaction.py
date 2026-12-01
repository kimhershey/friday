"""
@file test_redaction.py
@description 로그에서 비밀 값이 가려지는지 확인합니다(CMN-LOG-02, NF-09).
@module shared.tests.test_redaction
"""

import logging
from pathlib import Path

import pytest

from shared.config.settings import LoggingSettings
from shared.logging.redaction import REDACTED, SecretRedactor
from shared.logging.setup import configure_logging


def test_registered_secret_is_masked() -> None:
    redactor = SecretRedactor()
    redactor.register("s3cr3t-value-123456")

    assert redactor.redact("값은 s3cr3t-value-123456 입니다") == f"값은 {REDACTED} 입니다"


def test_short_literal_is_not_registered() -> None:
    redactor = SecretRedactor()
    redactor.register("abc")

    assert redactor.redact("abcdef") == "abcdef"


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ("Authorization: Bearer abc.def-123", "abc.def-123"),
        ("password=hunter2!", "hunter2!"),
        ('{"api_key": "k-98765"}', "k-98765"),
        ("FRIDAY_IF02_WEB_BACKEND_TOKEN=zzzzzzzz", "zzzzzzzz"),
        ("postgresql+asyncpg://friday:dbpass99@127.0.0.1:5432/friday", "dbpass99"),
    ],
)
def test_secret_shaped_text_is_masked(text: str, leaked: str) -> None:
    redacted = SecretRedactor().redact(text)

    assert leaked not in redacted
    assert REDACTED in redacted


def test_ordinary_text_is_left_alone() -> None:
    text = "백엔드 시작, 포트 8000, 토큰 확인 완료"

    assert SecretRedactor().redact(text) == text


def test_log_file_does_not_contain_secret(tmp_path: Path) -> None:
    settings = LoggingSettings(dir=tmp_path, _env_file=None)
    configure_logging("test-unit", settings)
    logger = logging.getLogger("friday.test")

    try:
        logger.warning("연결 실패: password=%s", "pw-should-not-appear")
        try:
            raise RuntimeError("token=exc-should-not-appear")
        except RuntimeError:
            logger.exception("오류")
    finally:
        logging.shutdown()

    written = (tmp_path / "test-unit.log").read_text(encoding="utf-8")
    assert "pw-should-not-appear" not in written
    assert "exc-should-not-appear" not in written
    assert "[test-unit]" in written
    assert "연결 실패" in written
