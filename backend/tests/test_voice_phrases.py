"""
@file test_voice_phrases.py
@description 멈춤 명령을 가려내는 규칙과 오류별 안내 문구를 확인합니다.
@module backend.tests.test_voice_phrases
"""

import pytest

from backend.app.services.voice_phrases import NOTICE_NO_ANSWER, is_stop_command, notice_for_error

_NAME = "프라이데이"


@pytest.mark.parametrize(
    "text",
    ["그만", "그만!", " 취소. ", "프라이데이 정지", "프라이데이, 그만해 줘.", "멈춰 줘", "스톱"],
)
def test_short_stop_phrases_are_stop_commands(text: str) -> None:
    assert is_stop_command(text, call_name=_NAME)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "프라이데이",
        "알람 취소해 줘",
        "그만두는 방법을 알려 줘",
        "음악 정지하고 불 꺼 줘",
        "취소 수수료가 얼마야?",
    ],
)
def test_sentences_that_only_mention_stopping_go_to_the_model(text: str) -> None:
    assert not is_stop_command(text, call_name=_NAME)


def test_stop_command_follows_the_configured_call_name() -> None:
    assert is_stop_command("금요일, 그만", call_name="금요일")
    assert not is_stop_command("금요일, 그만", call_name=_NAME)


def test_unknown_error_codes_get_the_general_notice() -> None:
    assert notice_for_error("slot_empty") != NOTICE_NO_ANSWER
    assert notice_for_error("something_new") == NOTICE_NO_ANSWER
