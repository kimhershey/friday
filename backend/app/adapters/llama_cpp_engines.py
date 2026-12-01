"""
@file llama_cpp_engines.py
@description 어댑터 — 자리마다 떠 있는 llama.cpp 서버(EU-08)로 가는 엔진을 만듭니다(IF-06).
@module backend.app.adapters.llama_cpp_engines

서버를 띄우고 모델을 바꿔 올리는 일은 작업 실행기의 GPU 관리자가 합니다. 여기서는 접속만 하고,
배정된 모델이 실제로 올라가 있는지는 서버가 알려 주는 모델 이름으로 확인합니다.
"""

import httpx

from backend.app.ports.chat_engines import EngineState
from harness.engines.llama_cpp import LlamaCppEngine
from harness.engines.openai_compatible import create_engine_client
from harness.engines.ports import ChatEngine
from harness.engines.profile import ModelProfile
from shared.config.settings import EngineLinkSettings

_HEALTH_PATH = "/health"
_MODELS_PATH = "/v1/models"
_STATE_TIMEOUT_SECONDS = 2.0


class LlamaCppEngineProvider:
    """
    자리별 llama.cpp 서버로 가는 엔진을 내주는 어댑터.

    @param settings: IF-06의 주소와 제한 시간(환경변수에서 읽은 값)
    """

    def __init__(self, settings: EngineLinkSettings) -> None:
        self._settings = settings
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _client(self, slot: str) -> httpx.AsyncClient:
        """자리의 HTTP 클라이언트를 내줍니다. 자리마다 하나를 만들어 다시 씁니다."""
        client = self._clients.get(slot)
        if client is None:
            client = create_engine_client(
                self._settings.base_url(slot),
                connect_timeout_seconds=self._settings.connect_timeout_seconds,
                read_timeout_seconds=self._settings.read_timeout_seconds,
            )
            self._clients[slot] = client
        return client

    def create(self, slot: str, profile: ModelProfile, model_alias: str) -> ChatEngine:
        """자리의 추론 서버를 부르는 엔진을 만듭니다."""
        return LlamaCppEngine(client=self._client(slot), profile=profile, model=model_alias)

    async def state(self, slot: str, model_alias: str) -> EngineState:
        """
        자리의 추론 서버에 배정된 모델이 올라가 있는지 봅니다.

        @param slot: 자리 이름
        @param model_alias: 올라가 있어야 할 모델의 이름
        """
        client = self._client(slot)
        try:
            health = await client.get(_HEALTH_PATH, timeout=_STATE_TIMEOUT_SECONDS)
            if health.status_code != httpx.codes.OK:
                return EngineState.LOADING
            models = await client.get(_MODELS_PATH, timeout=_STATE_TIMEOUT_SECONDS)
        except httpx.HTTPError:
            return EngineState.DOWN
        if models.status_code != httpx.codes.OK:
            return EngineState.LOADING

        # 자리 배정을 바꾼 직후에는 이전 모델이 아직 올라가 있을 수 있습니다.
        served = {str(item.get("id")) for item in models.json().get("data", [])}
        return EngineState.READY if model_alias in served else EngineState.LOADING

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        for client in self._clients.values():
            await client.aclose()
        self._clients.clear()
