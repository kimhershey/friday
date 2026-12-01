"""
@file service_token.py
@description 내부 통신 규약(CMN-PROTO-04) — 실행 단위 사이의 요청을 확인하는 서비스 토큰입니다(NF-08).
@module shared.protocol.service_token

토큰 값은 환경변수로만 받고 코드와 로그에 남기지 않습니다(규칙 8).
"""

import hmac
import secrets
import sys

AUTHORIZATION_HEADER = "Authorization"
_BEARER_PREFIX = "bearer "


def generate_service_token() -> str:
    """
    새 서비스 토큰을 만듭니다. 설치 스크립트가 .env를 만들 때 씁니다.

    @returns: 무작위 토큰
    """
    return secrets.token_urlsafe(32)


def build_authorization_value(token: str) -> str:
    """
    Authorization 머리말에 넣을 값을 만듭니다.

    @param token: 서비스 토큰
    @returns: "Bearer <토큰>"
    """
    return f"Bearer {token}"


def extract_bearer_token(authorization_value: str | None) -> str | None:
    """
    Authorization 머리말에서 토큰을 꺼냅니다.

    @param authorization_value: 머리말의 값
    @returns: 토큰. 머리말이 없거나 Bearer 꼴이 아니면 None
    """
    if authorization_value is None:
        return None
    if not authorization_value.lower().startswith(_BEARER_PREFIX):
        return None
    token = authorization_value[len(_BEARER_PREFIX) :].strip()
    return token or None


def verify_service_token(presented: str | None, expected: str) -> bool:
    """
    받은 토큰이 기대한 토큰과 같은지 시간 차이가 드러나지 않게 비교합니다.

    @param presented: 요청이 들고 온 토큰
    @param expected: 환경변수에서 읽은 토큰
    @returns: 같으면 True
    """
    if presented is None:
        return False
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


def main() -> None:
    """새 서비스 토큰 하나를 출력합니다. `.env`를 처음 채울 때 씁니다."""
    sys.stdout.write(f"{generate_service_token()}\n")


if __name__ == "__main__":
    main()
