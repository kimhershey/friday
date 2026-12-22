"""
@file user_profile_service.py
@description service 계층 — 프라이데이가 사용자를 부르는 이름을 읽고 바꿉니다. 대화의 상황 정보에 이 이름을 붙입니다.
@module backend.app.services.user_profile_service

값은 settings 테이블에 둡니다. 정한 이름이 없으면 프라이데이는 주어 없이 말합니다.
이름은 모델에 건네는 글에 들어가므로, 꼬리표로 읽힐 글자와 줄 바꿈은 저장하기 전에 뺍니다.
"""

import logging
import re

from backend.app.schemas.user_profile import CALL_NAME_MAX_LENGTH, UserProfileBody, UserProfileView
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository

logger = logging.getLogger(__name__)

_CALL_NAME_KEY = "profile.call_name"
# 상황 정보 블록의 꼬리표나 줄로 읽힐 글자.
_UNSAFE_CHARACTERS = re.compile(r"[<>\r\n\t]+")
_SPACES = re.compile(r"\s+")


def clean_call_name(name: object) -> str:
    """
    적은 이름을 저장할 꼴로 다듬습니다. 글이 아니면 빈 글입니다.

    @param name: 사용자가 적은 이름(또는 저장돼 있던 값)
    @returns: 앞뒤 빈칸과 꼬리표 글자를 뺀, 한도 안의 이름
    """
    if not isinstance(name, str):
        return ""
    cleaned = _SPACES.sub(" ", _UNSAFE_CHARACTERS.sub(" ", name)).strip()
    return cleaned[:CALL_NAME_MAX_LENGTH].strip()


class UserProfileService:
    """사용자 정보(부르는 이름) 서비스."""

    def __init__(self, *, session_factory: SessionFactory) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        """
        self._session_factory = session_factory

    async def call_name(self) -> str | None:
        """
        프라이데이가 사용자를 부르는 이름을 읽습니다.

        @returns: 정한 이름. 정하지 않았으면 None
        """
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(_CALL_NAME_KEY)
        return clean_call_name(stored) or None

    async def get_profile(self) -> UserProfileView:
        """사용자 정보를 읽습니다."""
        return UserProfileView(call_name=await self.call_name() or "")

    async def update_profile(self, body: UserProfileBody) -> UserProfileView:
        """
        부르는 이름을 바꿉니다. 빈 글이면 정한 이름을 지웁니다.

        @param body: 바꿀 값
        @returns: 바꾼 뒤의 사용자 정보
        """
        name = clean_call_name(body.call_name)
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(_CALL_NAME_KEY, name)
        # 이름은 로그에 남기지 않고, 정했는지만 남깁니다.
        logger.info("부르는 이름을 바꿨습니다 (정함=%s)", bool(name))
        return UserProfileView(call_name=name)
