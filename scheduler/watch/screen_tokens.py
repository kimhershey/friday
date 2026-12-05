"""
@file screen_tokens.py
@description 프로세스 감시(SCH-WATCH-01) — 화면 토큰을 만들어 웹 서버와 호스트 에이전트에 줄 환경변수로 바꿉니다(NF-08).
@module scheduler.watch.screen_tokens

로그인이 없으므로 프라이데이가 띄운 창만 화면과 API를 쓰게 합니다. 작업 실행기가 뜰 때마다 토큰을 새로 만들고,
웹 서버(확인하는 쪽)와 호스트 에이전트(창을 여는 쪽)에 같은 값을 줍니다. 값은 로그에 남기지 않습니다.
"""

import secrets
from dataclasses import dataclass, field

from shared.config.settings import SCREEN_MAIN_TOKEN_VARIABLE, SCREEN_OVERLAY_TOKEN_VARIABLE

_TOKEN_BYTES = 32


@dataclass(frozen=True)
class ScreenTokens:
    """
    화면마다의 토큰. 값이 로그에 찍히지 않도록 글로 바꿀 때는 감춥니다.

    @param main: 프라이데이 화면(EU-13)의 토큰. 화면과 모든 API를 씁니다.
    @param overlay: 상태 표시 화면(EU-15)의 토큰. 막과 마크의 화면과 상태 스트림만 읽습니다.
    """

    main: str = field(repr=False)
    overlay: str = field(repr=False)

    def environment(self) -> dict[str, str]:
        """
        자식 프로세스에 줄 환경변수로 바꿉니다.

        @returns: 환경변수의 이름과 값
        """
        return {
            SCREEN_MAIN_TOKEN_VARIABLE: self.main,
            SCREEN_OVERLAY_TOKEN_VARIABLE: self.overlay,
        }


def new_screen_tokens() -> ScreenTokens:
    """
    화면 토큰을 새로 만듭니다. 두 화면의 토큰은 서로 다릅니다.

    @returns: 새 화면 토큰
    """
    return ScreenTokens(
        main=secrets.token_urlsafe(_TOKEN_BYTES),
        overlay=secrets.token_urlsafe(_TOKEN_BYTES),
    )
