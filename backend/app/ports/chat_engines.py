"""
@file chat_engines.py
@description 인터페이스 — 자리의 추론 엔진을 만들고 상태를 묻는 약속입니다(IF-06, 규칙 7).
@module backend.app.ports.chat_engines
"""

from enum import StrEnum
from typing import Protocol

from harness.engines.ports import ChatEngine
from harness.engines.profile import ModelProfile


class EngineState(StrEnum):
    """자리의 추론 서버가 지금 어떤지."""

    READY = "ready"  # 배정된 모델이 올라가 요청을 받을 수 있음
    LOADING = "loading"  # 서버는 떴지만 모델을 올리는 중이거나 다른 모델이 올라가 있음
    DOWN = "down"  # 서버에 접속할 수 없음


class ChatEngineProvider(Protocol):
    """자리별 추론 엔진을 내주는 쪽의 인터페이스."""

    def create(self, slot: str, profile: ModelProfile, model_alias: str) -> ChatEngine:
        """
        자리의 추론 서버를 부르는 엔진을 만듭니다.

        @param slot: 자리 이름
        @param profile: 자리에 꽂힌 모델의 프로필
        @param model_alias: 추론 서버가 모델을 올릴 때 붙인 이름(모델 번호)
        """
        ...

    async def state(self, slot: str, model_alias: str) -> EngineState:
        """자리의 추론 서버에 배정된 모델이 올라가 있는지 봅니다."""
        ...

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        ...
