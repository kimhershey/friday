"""
@file llama_cpp.py
@description 엔진 어댑터(HRN-ENG-02) — llama.cpp 서버(EU-08)를 부릅니다(IF-06).
@module harness.engines.llama_cpp

OpenAI 방식의 대화 API 위에 llama.cpp 서버만의 것을 더합니다: 앞부분 재사용(cache_prompt),
샘플링 값(top_k, min_p, repeat_penalty), 상태 확인(/health), 토큰 세기(/tokenize).
서버를 띄우고 내리는 일은 여기서 하지 않고 GPU 관리자(SCH-GPU)만 지시합니다.
"""

from typing import Any

import httpx

from harness.engines.openai_compatible import OpenAICompatibleEngine
from harness.engines.ports import ChatRequest

_HEALTH_PATH = "/health"
_TOKENIZE_PATH = "/tokenize"


class LlamaCppEngine(OpenAICompatibleEngine):
    """llama.cpp 서버를 부르는 어댑터."""

    def _extra_payload(self, request: ChatRequest) -> dict[str, Any]:
        """llama.cpp 서버만 받는 요청 항목을 채웁니다."""
        generation = request.generation
        # 바뀌지 않는 앞부분(지시문, 도구 정의, 지난 대화)을 다시 계산하지 않게 합니다.
        extra: dict[str, Any] = {"cache_prompt": True}
        if generation.top_k is not None:
            extra["top_k"] = generation.top_k
        if generation.min_p is not None:
            extra["min_p"] = generation.min_p
        if generation.repeat_penalty is not None:
            extra["repeat_penalty"] = generation.repeat_penalty
        return extra

    async def count_tokens(self, text: str) -> int | None:
        """
        서버의 토크나이저로 글의 토큰 수를 셉니다.

        @param text: 셀 글
        @returns 토큰 수. 서버가 답하지 못하면 None
        """
        try:
            response = await self._client.post(_TOKENIZE_PATH, json={"content": text})
        except httpx.HTTPError:
            return None
        if response.status_code != httpx.codes.OK:
            return None

        tokens = response.json().get("tokens")
        if not isinstance(tokens, list):
            return None
        return len(tokens)

    async def is_ready(self) -> bool:
        """모델을 다 올렸는지 봅니다. 올리는 중에는 서버가 503을 답합니다."""
        return await self._get_status(_HEALTH_PATH) == httpx.codes.OK
