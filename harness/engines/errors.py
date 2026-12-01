"""
@file errors.py
@description 엔진 어댑터(HRN-ENG) — 추론 엔진을 부르다 나는 오류의 종류입니다.
@module harness.engines.errors
"""


class EngineError(Exception):
    """추론 엔진 호출의 오류. 하위 종류로 다시 시도할 만한지 가릅니다."""


class EngineUnavailableError(EngineError):
    """엔진에 접속하지 못했을 때의 오류. 서버가 내려가 있거나 모델을 올리는 중입니다."""


class EngineTimeoutError(EngineError):
    """엔진이 정한 시간 안에 답하지 않았을 때의 오류."""


class EngineResponseError(EngineError):
    """
    엔진이 오류를 답했거나 알 수 없는 형식으로 답했을 때의 오류.

    @param status_code: HTTP 상태 코드. 스트림 도중의 오류면 None
    """

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class UnsupportedInputError(EngineError):
    """프로필이 받지 못하는 입력(이미지 등)을 넘겼을 때의 오류."""
