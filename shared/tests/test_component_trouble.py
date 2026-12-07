"""
@file test_component_trouble.py
@description 구성 요소가 거듭 멈췄다고 알리는 글(PW-07)을 확인합니다.
@module shared.tests.test_component_trouble
"""

import pytest

from shared.domain.component_trouble import TroubledComponent, trouble_message, trouble_title


def test_the_message_names_the_component_the_count_and_the_wait() -> None:
    message = trouble_message("ko", TroubledComponent.BACKEND, failure_count=5, retry_seconds=300)

    assert message.startswith("백엔드가 5번 거듭 멈췄습니다. 5분 뒤에 다시 띄웁니다.")
    assert "로그" in message


@pytest.mark.parametrize(("seconds", "minutes"), [(0, 1), (30, 1), (60, 1), (61, 2), (300, 5)])
def test_the_wait_is_rounded_up_to_whole_minutes(seconds: float, minutes: int) -> None:
    message = trouble_message("en", TroubledComponent.WEB, failure_count=3, retry_seconds=seconds)

    assert f"in {minutes} min." in message
    assert message.startswith("The web server stopped 3 times in a row.")


@pytest.mark.parametrize("locale", ["ko", "en"])
def test_every_component_has_a_name_in_every_language(locale: str) -> None:
    for component in TroubledComponent:
        message = trouble_message(locale, component, failure_count=5, retry_seconds=300)

        assert "{" not in message
    assert trouble_title(locale)


def test_an_unknown_language_falls_back_to_korean() -> None:
    assert trouble_title("fr") == trouble_title("ko")
    assert trouble_message(
        "fr", TroubledComponent.HOST_AGENT, failure_count=5, retry_seconds=300
    ).startswith("호스트 에이전트가")
