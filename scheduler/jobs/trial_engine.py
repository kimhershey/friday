"""
@file trial_engine.py
@description 작업 큐(SCH-JOBS) — 시험 삼아 올린 모델의 서버에 붙는 엔진을 엽니다.
@module scheduler.jobs.trial_engine

모델 가져오기의 시험 대화와 모델 평가가 같은 방법으로 시험 서버에 붙습니다.
추론 서버의 SDK를 다루는 코드는 harness.engines에만 있고, 여기는 그것을 조립만 합니다.
"""

import contextlib
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager

from harness.engines.llama_cpp import LlamaCppEngine
from harness.engines.openai_compatible import create_engine_client
from harness.engines.ports import ChatEngine
from harness.engines.profile import ModelProfile
from shared.config.settings import EngineLinkSettings

# 서버의 주소, 모델 프로필, 서버에 올린 모델의 별칭을 받아 엔진을 여는 함수
EngineFactory = Callable[[str, ModelProfile, str], AbstractAsyncContextManager[ChatEngine]]


def trial_engine_factory(link: EngineLinkSettings) -> EngineFactory:
    """
    llama.cpp 시험 서버로 가는 엔진을 여는 함수를 만듭니다.

    @param link: 추론 서버로 가는 연결의 제한 시간(IF-06)
    @returns 엔진을 열고, 다 쓰면 연결을 닫는 함수
    """

    @contextlib.asynccontextmanager
    async def open_engine(
        base_url: str, profile: ModelProfile, model_alias: str
    ) -> AsyncIterator[ChatEngine]:
        client = create_engine_client(
            base_url,
            connect_timeout_seconds=link.connect_timeout_seconds,
            read_timeout_seconds=link.read_timeout_seconds,
        )
        try:
            yield LlamaCppEngine(client=client, profile=profile, model=model_alias)
        finally:
            await client.aclose()

    return open_engine
