"""
@file openai_compatible.py
@description 엔진 어댑터(HRN-ENG-03) — OpenAI 방식의 대화 API를 내주는 추론 서버를 부릅니다.
@module harness.engines.openai_compatible

llama.cpp 어댑터도 이 어댑터를 바탕으로 합니다. 서버 주소와 시간 제한은 부르는 쪽이
환경변수에서 읽어 `create_engine_client`로 넘깁니다(규칙 9).
"""

import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any

import httpx

from harness.engines.errors import (
    EngineError,
    EngineResponseError,
    EngineTimeoutError,
    EngineUnavailableError,
)
from harness.engines.input_conversion import convert_messages
from harness.engines.ports import (
    ChatRequest,
    EngineEvent,
    Finished,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    ToolCallDelta,
    Usage,
)
from harness.engines.profile import ModelProfile, ToolDelivery
from harness.parsing.reasoning_splitter import ReasoningMarkerSplitter

_CHAT_PATH = "/v1/chat/completions"
_MODELS_PATH = "/v1/models"
_DATA_PREFIX = "data:"
_DONE_MARK = "[DONE]"
_ERROR_DETAIL_LIMIT = 300
_READY_TIMEOUT_SECONDS = 2.0
_ENGINE_TOOL_DELIVERIES = (ToolDelivery.ENGINE, ToolDelivery.GENERIC)


def create_engine_client(
    base_url: str,
    *,
    connect_timeout_seconds: float,
    read_timeout_seconds: float,
    api_key: str | None = None,
) -> httpx.AsyncClient:
    """
    추론 서버로 가는 HTTP 클라이언트를 만듭니다. 다 쓰면 부르는 쪽이 닫습니다.

    @param base_url: 서버 주소(환경변수에서 읽은 값)
    @param connect_timeout_seconds: 접속 제한 시간
    @param read_timeout_seconds: 조각 하나를 기다리는 제한 시간
    @param api_key: 서버가 키를 요구할 때의 값. 로그에 남기지 않습니다.
    """
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    timeout = httpx.Timeout(
        connect=connect_timeout_seconds,
        read=read_timeout_seconds,
        write=read_timeout_seconds,
        pool=connect_timeout_seconds,
    )
    return httpx.AsyncClient(base_url=base_url, headers=headers, timeout=timeout)


def _finish_reason(raw: str | None) -> FinishReason:
    """엔진이 준 종료 사유를 표준 값으로 바꿉니다."""
    if raw is None:
        return FinishReason.OTHER
    try:
        return FinishReason(raw)
    except ValueError:
        return FinishReason.OTHER


def _should_prefill(request: ChatRequest, profile: ModelProfile) -> bool:
    """
    답의 첫머리를 미리 채울지 정합니다.

    추론을 켜고 끌 수 있는 프로필에서 끈 요청에는 채우지 않습니다. 도구 호출만 받는 요청은 엔진이
    출력을 문법으로 묶는데, 앞채움한 글이 그 문법에 맞지 않아 엔진이 요청을 받지 않으므로 채우지 않습니다.
    """
    reasoning = profile.reasoning
    if reasoning.prefill is None or request.require_tool:
        return False
    return request.reasoning or not reasoning.supported


def _usage(raw: dict[str, Any] | None) -> Usage | None:
    """엔진이 준 토큰 사용량을 읽습니다."""
    if not raw:
        return None
    details = raw.get("prompt_tokens_details") or {}
    return Usage(
        prompt_tokens=int(raw.get("prompt_tokens", 0)),
        completion_tokens=int(raw.get("completion_tokens", 0)),
        cached_tokens=details.get("cached_tokens"),
    )


class OpenAICompatibleEngine:
    """
    OpenAI 방식의 대화 API를 부르는 어댑터.

    @param client: 서버 주소와 시간 제한이 든 HTTP 클라이언트
    @param profile: 서버에 올라가 있는 모델의 프로필
    @param model: 서버가 모델 이름을 요구할 때의 이름
    """

    def __init__(
        self, *, client: httpx.AsyncClient, profile: ModelProfile, model: str | None = None
    ) -> None:
        self._client = client
        self._profile = profile
        self._model = model

    @property
    def profile(self) -> ModelProfile:
        """이 엔진에 올라가 있는 모델의 프로필."""
        return self._profile

    def _extra_payload(self, request: ChatRequest) -> dict[str, Any]:
        """엔진마다 더 넣는 요청 항목. 하위 어댑터가 채웁니다."""
        return {}

    def build_payload(self, request: ChatRequest) -> dict[str, Any]:
        """
        추론 요청을 서버에 보낼 본문으로 바꿉니다.

        @param request: 추론 요청
        """
        profile = self._profile
        generation = request.generation
        messages = convert_messages(request.messages, profile, request.image_urls)
        if _should_prefill(request, profile):
            # 마지막 assistant 메시지는 엔진이 답의 첫머리로 이어 씁니다(앞채움).
            messages.append({"role": "assistant", "content": profile.reasoning.prefill})
        payload: dict[str, Any] = {
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self._model is not None:
            payload["model"] = self._model

        # 생성 설정: 값이 없는 항목은 엔진의 기본값에 맡깁니다.
        if generation.temperature is not None:
            payload["temperature"] = generation.temperature
        if generation.top_p is not None:
            payload["top_p"] = generation.top_p
        if generation.max_tokens is not None:
            payload["max_tokens"] = generation.max_tokens
        if generation.stop:
            payload["stop"] = list(generation.stop)

        # 도구 정의: 엔진에 목록으로 넘기는 방식일 때만 넣습니다. 순서는 받은 그대로 둡니다.
        if request.tools and profile.tool_delivery in _ENGINE_TOOL_DELIVERIES:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
            # 도구 실행 단계: 엔진이 출력을 도구 호출로 묶어 글로 답하지 못하게 합니다.
            if request.require_tool:
                payload["tool_choice"] = "required"

        # 추론 제어: 프로필에 템플릿 옵션이 있으면 켜고 끄는 값을 넘깁니다.
        option = profile.reasoning.template_option
        if profile.reasoning.supported and option is not None:
            payload["chat_template_kwargs"] = {option: request.reasoning}

        payload.update(self._extra_payload(request))
        return payload

    def _parse_chunk(
        self, chunk: dict[str, Any]
    ) -> list[TextDelta | ReasoningDelta | ToolCallDelta]:
        """스트림의 조각 하나에서 글, 추론 내용, 도구 호출 조각을 꺼냅니다."""
        choices = chunk.get("choices") or []
        if not choices:
            return []
        delta = choices[0].get("delta") or {}
        events: list[TextDelta | ReasoningDelta | ToolCallDelta] = []

        reasoning = delta.get("reasoning_content")
        if reasoning:
            events.append(ReasoningDelta(reasoning))

        content = delta.get("content")
        if content:
            events.append(TextDelta(content))

        for call in delta.get("tool_calls") or []:
            function = call.get("function") or {}
            events.append(
                ToolCallDelta(
                    index=int(call.get("index", 0)),
                    id=call.get("id"),
                    name=function.get("name"),
                    arguments=function.get("arguments") or "",
                )
            )
        return events

    async def _stream(self, payload: dict[str, Any]) -> AsyncGenerator[EngineEvent]:
        """서버에 요청을 보내고 조각을 받아 옵니다."""
        finish_reason: str | None = None
        usage: Usage | None = None

        async with self._client.stream("POST", _CHAT_PATH, json=payload) as response:
            # 오류 응답: 본문의 앞부분만 오류에 담습니다.
            if response.status_code >= httpx.codes.BAD_REQUEST:
                body = (await response.aread()).decode("utf-8", errors="replace")
                detail = body[:_ERROR_DETAIL_LIMIT]
                raise EngineResponseError(
                    f"추론 서버가 오류를 답했습니다({response.status_code}): {detail}",
                    status_code=response.status_code,
                )

            async for line in response.aiter_lines():
                if not line.startswith(_DATA_PREFIX):
                    continue
                data = line[len(_DATA_PREFIX) :].strip()
                if data == _DONE_MARK:
                    break

                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError as error:
                    raise EngineResponseError("추론 서버의 응답을 읽을 수 없습니다") from error
                if "error" in chunk:
                    raise EngineResponseError("추론 서버가 생성 도중 오류를 알렸습니다")

                for event in self._parse_chunk(chunk):
                    yield event

                choices = chunk.get("choices") or []
                if choices and choices[0].get("finish_reason"):
                    finish_reason = choices[0]["finish_reason"]
                if chunk.get("usage"):
                    usage = _usage(chunk["usage"])

        if finish_reason is None:
            raise EngineResponseError("추론 서버의 응답이 끝나기 전에 끊겼습니다")
        yield Finished(reason=_finish_reason(finish_reason), usage=usage)

    async def _split_reasoning(
        self, events: AsyncGenerator[EngineEvent], splitter: ReasoningMarkerSplitter
    ) -> AsyncGenerator[EngineEvent]:
        """답 안에 표시로 섞여 온 추론 내용을 갈라냅니다."""
        async for event in events:
            if isinstance(event, TextDelta):
                for split in splitter.feed(event.text):
                    yield split
                continue
            if isinstance(event, Finished):
                for split in splitter.flush():
                    yield split
            yield event

    async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
        """
        답을 조각으로 받아 옵니다. 마지막 조각은 항상 `Finished`입니다.

        @param request: 추론 요청
        """
        payload = self.build_payload(request)
        events = self._stream(payload)

        # 엔진이 추론 내용을 나눠 주지 않는 모델은 프로필의 표시로 직접 가릅니다.
        reasoning = self._profile.reasoning
        if reasoning.open_marker is not None and reasoning.close_marker is not None:
            splitter = ReasoningMarkerSplitter(reasoning.open_marker, reasoning.close_marker)
            events = self._split_reasoning(events, splitter)

        try:
            # 받는 쪽이 그만두면 서버로 가는 연결도 바로 닫히게 합니다.
            async with aclosing(events) as stream:
                async for event in stream:
                    yield event
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise EngineUnavailableError("추론 서버에 접속할 수 없습니다") from error
        except httpx.TimeoutException as error:
            raise EngineTimeoutError("추론 서버가 제때 답하지 않았습니다") from error
        except httpx.HTTPError as error:
            raise EngineResponseError("추론 서버와의 연결이 끊겼습니다") from error

    async def count_tokens(self, text: str) -> int | None:
        """OpenAI 방식의 API에는 토큰을 세는 길이 없어 None을 내줍니다."""
        return None

    async def _get_status(self, path: str) -> int | None:
        """상태 확인용 GET 요청을 보내 상태 코드를 받습니다. 접속하지 못하면 None입니다."""
        try:
            response = await self._client.get(path, timeout=_READY_TIMEOUT_SECONDS)
        except httpx.HTTPError:
            return None
        return response.status_code

    async def is_ready(self) -> bool:
        """모델 목록을 물어 서버가 요청을 받을 수 있는지 봅니다."""
        return await self._get_status(_MODELS_PATH) == httpx.codes.OK


__all__ = ["EngineError", "OpenAICompatibleEngine", "create_engine_client"]
