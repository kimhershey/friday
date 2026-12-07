"""
@file component_trouble.py
@description 공용 낱말 — 거듭 멈춘 구성 요소와, 그것을 사용자에게 알리는 글입니다(PW-07).
@module shared.domain.component_trouble

구성 요소가 멈추면 작업 실행기가 다시 띄웁니다. 정해 둔 횟수만큼 거듭 멈추면 한동안 쉬었다가 다시
띄우는데, 그때 사용자에게 알리는 글을 여기서 만듭니다. 글은 표시 언어(ko, en)마다 한 벌씩 둡니다.
"""

from enum import StrEnum

_SECONDS_IN_MINUTE = 60
_DEFAULT_LANGUAGE = "ko"


class TroubledComponent(StrEnum):
    """거듭 멈췄다고 알리는 구성 요소."""

    BACKEND = "backend"
    WEB = "web"
    HOST_AGENT = "host_agent"
    CHAT_MODEL = "chat_model"
    SPEECH_RECOGNITION = "speech_recognition"
    SPEECH_SYNTHESIS = "speech_synthesis"
    # 위의 어느 것도 아닌 실행 단위.
    OTHER = "other"


_NAMES: dict[str, dict[TroubledComponent, str]] = {
    "ko": {
        TroubledComponent.BACKEND: "백엔드",
        TroubledComponent.WEB: "웹 서버",
        TroubledComponent.HOST_AGENT: "호스트 에이전트",
        TroubledComponent.CHAT_MODEL: "대화 모델 서버",
        TroubledComponent.SPEECH_RECOGNITION: "음성 인식 서버",
        TroubledComponent.SPEECH_SYNTHESIS: "음성 합성 서버",
        TroubledComponent.OTHER: "구성 요소",
    },
    "en": {
        TroubledComponent.BACKEND: "The backend",
        TroubledComponent.WEB: "The web server",
        TroubledComponent.HOST_AGENT: "The host agent",
        TroubledComponent.CHAT_MODEL: "The chat model server",
        TroubledComponent.SPEECH_RECOGNITION: "The speech recognition server",
        TroubledComponent.SPEECH_SYNTHESIS: "The speech synthesis server",
        TroubledComponent.OTHER: "A component",
    },
}

_TITLES = {"ko": "FRIDAY 구성 요소 문제", "en": "FRIDAY component problem"}

# 이름은 모두 받침 없이 끝나므로 조사는 "가"로 둡니다.
_MESSAGES = {
    "ko": (
        "{name}가 {count}번 거듭 멈췄습니다. {minutes}분 뒤에 다시 띄웁니다.\n"
        "그동안 프라이데이의 일부가 동작하지 않을 수 있습니다. 계속되면 로그를 확인해 주세요."
    ),
    "en": (
        "{name} stopped {count} times in a row. FRIDAY will start it again in {minutes} min.\n"
        "Until then, part of FRIDAY may not work. If this continues, check the logs."
    ),
}


def _language(locale: str) -> str:
    """글이 있는 표시 언어면 그대로, 아니면 한국어를 고릅니다."""
    return locale if locale in _MESSAGES else _DEFAULT_LANGUAGE


def trouble_title(locale: str) -> str:
    """
    알림의 제목을 내줍니다.

    @param locale: 표시 언어(ko, en)
    @returns: 제목
    """
    return _TITLES[_language(locale)]


def trouble_message(
    locale: str, component: TroubledComponent, *, failure_count: int, retry_seconds: float
) -> str:
    """
    구성 요소가 거듭 멈췄다고 알리는 글을 만듭니다.

    @param locale: 표시 언어(ko, en)
    @param component: 거듭 멈춘 구성 요소
    @param failure_count: 정해 둔 시간 안에 멈춘 횟수
    @param retry_seconds: 다시 띄우기까지 쉬는 시간(초). 분으로 올려 적고, 1분보다 짧아도 1분으로 적습니다.
    @returns: 알리는 글
    """
    language = _language(locale)
    minutes = max(1, -(-int(retry_seconds) // _SECONDS_IN_MINUTE))
    return _MESSAGES[language].format(
        name=_NAMES[language][component], count=failure_count, minutes=minutes
    )
