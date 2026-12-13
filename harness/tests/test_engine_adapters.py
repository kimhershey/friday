"""
@file test_engine_adapters.py
@description OpenAI 호환 어댑터와 llama.cpp 어댑터(HRN-ENG-02, 03)를 가짜 추론 서버로 확인합니다.
@module harness.tests.test_engine_adapters

요청 본문과 스트림 해석은 가짜 전송 계층으로, 취소했을 때 연결이 닫히는지는 실제 소켓으로 봅니다.
실제 llama.cpp 서버와 모델로 하는 확인은 검증 항목 V7에서 따로 합니다.
"""

import asyncio
import json
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from typing import Any

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import StreamingResponse
from starlette.routing import Route

from harness.engines.errors import (
    EngineResponseError,
    EngineTimeoutError,
    EngineUnavailableError,
)
from harness.engines.llama_cpp import LlamaCppEngine
from harness.engines.openai_compatible import OpenAICompatibleEngine, create_engine_client
from harness.engines.ports import (
    ChatRequest,
    EngineEvent,
    Finished,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    ToolCallDelta,
    ToolDefinition,
)
from harness.engines.profile import (
    GenerationDefaults,
    ModelProfile,
    ReasoningControl,
    ToolDelivery,
)
from harness.messages import system_message, user_message
from harness.tests.support import make_profile

_REQUEST = ChatRequest(messages=(system_message("지시문"), user_message("안녕")))


def _sse(*chunks: dict[str, Any]) -> bytes:
    """조각들을 서버가 보내는 스트림 본문으로 만듭니다."""
    lines = [f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def _delta(delta: dict[str, Any], finish_reason: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://engine.test")


async def _collect(engine: OpenAICompatibleEngine, request: ChatRequest) -> list[EngineEvent]:
    return [event async for event in engine.stream_chat(request)]


async def test_stream_is_parsed_into_text_reasoning_and_usage() -> None:
    body = _sse(
        _delta({"role": "assistant", "content": ""}),
        _delta({"reasoning_content": "인사에 답하자."}),
        _delta({"content": "안녕하"}),
        _delta({"content": "세요."}),
        _delta({}, finish_reason="stop"),
        {
            "choices": [],
            "usage": {
                "prompt_tokens": 30,
                "completion_tokens": 5,
                "prompt_tokens_details": {"cached_tokens": 20},
            },
        },
    )
    async with _client(lambda request: httpx.Response(200, content=body)) as client:
        engine = OpenAICompatibleEngine(client=client, profile=make_profile())

        events = await _collect(engine, _REQUEST)

    assert events[:3] == [ReasoningDelta("인사에 답하자."), TextDelta("안녕하"), TextDelta("세요.")]
    finished = events[-1]
    assert isinstance(finished, Finished)
    assert finished.reason is FinishReason.STOP
    assert finished.usage is not None
    assert (finished.usage.prompt_tokens, finished.usage.cached_tokens) == (30, 20)


async def test_tool_call_fragments_are_passed_through() -> None:
    body = _sse(
        _delta(
            {
                "tool_calls": [
                    {"index": 0, "id": "call_9", "function": {"name": "clock", "arguments": ""}}
                ]
            }
        ),
        _delta({"tool_calls": [{"index": 0, "function": {"arguments": '{"zone":"서울"}'}}]}),
        _delta({}, finish_reason="tool_calls"),
    )
    async with _client(lambda request: httpx.Response(200, content=body)) as client:
        engine = OpenAICompatibleEngine(client=client, profile=make_profile())

        events = await _collect(engine, _REQUEST)

    assert events[0] == ToolCallDelta(index=0, id="call_9", name="clock", arguments="")
    assert events[1] == ToolCallDelta(index=0, arguments='{"zone":"서울"}')
    assert events[-1] == Finished(reason=FinishReason.TOOL_CALLS)


async def test_marker_reasoning_is_split_by_the_adapter() -> None:
    profile = make_profile(
        reasoning=ReasoningControl(supported=True, open_marker="<think>", close_marker="</think>")
    )
    body = _sse(
        _delta({"content": "<think>속으로"}),
        _delta({"content": " 생각</think>답입니다."}),
        _delta({}, finish_reason="stop"),
    )
    async with _client(lambda request: httpx.Response(200, content=body)) as client:
        engine = OpenAICompatibleEngine(client=client, profile=profile)

        events = await _collect(engine, _REQUEST)

    reasoning = "".join(e.text for e in events if isinstance(e, ReasoningDelta))
    answer = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert (reasoning, answer) == ("속으로 생각", "답입니다.")
    assert isinstance(events[-1], Finished)


def test_payload_follows_profile_and_generation_settings() -> None:
    profile = make_profile(
        reasoning=ReasoningControl(supported=True, template_option="enable_thinking")
    )
    tool = ToolDefinition(name="clock", description="지금 시각")
    request = ChatRequest(
        messages=_REQUEST.messages,
        tools=(tool,),
        generation=GenerationDefaults(
            temperature=0.7,
            top_k=20,
            min_p=0.05,
            repeat_penalty=1.05,
            max_tokens=4000,
            stop=("끝",),
        ),
        reasoning=True,
    )
    client = _client(lambda request: httpx.Response(200))

    base = OpenAICompatibleEngine(client=client, profile=profile, model="main").build_payload(
        request
    )
    llama = LlamaCppEngine(client=client, profile=profile).build_payload(request)

    assert base["model"] == "main"
    assert base["stream"] is True
    assert base["temperature"] == 0.7
    assert base["max_tokens"] == 4000
    assert base["stop"] == ["끝"]
    assert base["tools"][0]["function"]["name"] == "clock"
    assert base["chat_template_kwargs"] == {"enable_thinking": True}
    assert "top_k" not in base
    assert "model" not in llama
    assert llama["cache_prompt"] is True
    assert (llama["top_k"], llama["min_p"], llama["repeat_penalty"]) == (20, 0.05, 1.05)


def test_tool_step_asks_the_engine_for_a_tool_call_only() -> None:
    client = _client(lambda request: httpx.Response(200))
    tools = (ToolDefinition(name="clock", description="시각"),)
    engine = OpenAICompatibleEngine(client=client, profile=make_profile())

    required = engine.build_payload(
        ChatRequest(messages=_REQUEST.messages, tools=tools, require_tool=True)
    )
    usual = engine.build_payload(ChatRequest(messages=_REQUEST.messages, tools=tools))

    assert required["tool_choice"] == "required"
    assert "tool_choice" not in usual
    assert make_profile().can_require_tool
    assert not make_profile(tool_delivery=ToolDelivery.TEXT).can_require_tool


def test_answer_is_prefilled_to_open_reasoning() -> None:
    client = _client(lambda request: httpx.Response(200))
    tools = (ToolDefinition(name="clock", description="시각"),)
    always = make_profile(reasoning=ReasoningControl(prefill="<think>"))
    switchable = make_profile(
        reasoning=ReasoningControl(
            supported=True, template_option="enable_thinking", prefill="<think>"
        )
    )

    def last(profile: ModelProfile, request: ChatRequest) -> dict[str, object]:
        payload = OpenAICompatibleEngine(client=client, profile=profile).build_payload(request)
        messages: list[dict[str, object]] = payload["messages"]
        return messages[-1]

    usual = ChatRequest(messages=_REQUEST.messages, tools=tools)
    # 늘 생각하는 모델: 답의 첫머리에 생각을 여는 토큰을 채웁니다.
    assert last(always, usual) == {"role": "assistant", "content": "<think>"}
    # 도구 호출만 받는 요청에는 채우지 않습니다(엔진의 문법과 부딪힘).
    tool_only = ChatRequest(messages=_REQUEST.messages, tools=tools, require_tool=True)
    assert last(always, tool_only)["role"] == "user"
    # 켜고 끌 수 있는 모델: 켠 요청에만 채웁니다.
    assert last(switchable, usual)["role"] == "user"
    thinking = ChatRequest(messages=_REQUEST.messages, tools=tools, reasoning=True)
    assert last(switchable, thinking)["content"] == "<think>"
    # 앞채움이 없는 프로필은 그대로입니다.
    assert last(make_profile(), usual)["role"] == "user"


def test_tools_are_not_sent_when_profile_does_not_use_engine_delivery() -> None:
    client = _client(lambda request: httpx.Response(200))
    request = ChatRequest(
        messages=_REQUEST.messages, tools=(ToolDefinition(name="clock", description="시각"),)
    )

    for delivery in (ToolDelivery.NONE, ToolDelivery.TEXT):
        engine = OpenAICompatibleEngine(client=client, profile=make_profile(tool_delivery=delivery))
        assert "tools" not in engine.build_payload(request)


async def test_error_status_becomes_response_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "Loading model"}})

    async with _client(handler) as client:
        engine = OpenAICompatibleEngine(client=client, profile=make_profile())

        with pytest.raises(EngineResponseError) as raised:
            await _collect(engine, _REQUEST)

    assert raised.value.status_code == 503


async def test_connection_failure_and_timeout_are_told_apart() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def stall(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    async with _client(refuse) as client:
        engine = OpenAICompatibleEngine(client=client, profile=make_profile())
        with pytest.raises(EngineUnavailableError):
            await _collect(engine, _REQUEST)
        assert not await engine.is_ready()

    async with _client(stall) as client:
        engine = OpenAICompatibleEngine(client=client, profile=make_profile())
        with pytest.raises(EngineTimeoutError):
            await _collect(engine, _REQUEST)


async def test_stream_cut_before_finish_is_an_error() -> None:
    body = b'data: {"choices":[{"index":0,"delta":{"content":"\xec\x95\x88"},"finish_reason":null}]}\n\n'

    async with _client(lambda request: httpx.Response(200, content=body)) as client:
        engine = OpenAICompatibleEngine(client=client, profile=make_profile())

        with pytest.raises(EngineResponseError):
            await _collect(engine, _REQUEST)


async def test_llama_cpp_health_and_tokenize() -> None:
    state = {"loading": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            status = 503 if state["loading"] else 200
            return httpx.Response(status, json={"status": "loading" if state["loading"] else "ok"})
        if request.url.path == "/tokenize":
            content = json.loads(request.content)["content"]
            return httpx.Response(200, json={"tokens": list(range(len(content)))})
        return httpx.Response(404)

    async with _client(handler) as client:
        engine = LlamaCppEngine(client=client, profile=make_profile())

        assert not await engine.is_ready()
        state["loading"] = False
        assert await engine.is_ready()
        assert await engine.count_tokens("안녕하세요") == 5


def test_client_sends_api_key_only_when_given() -> None:
    with_key = create_engine_client(
        "http://127.0.0.1:1", connect_timeout_seconds=1, read_timeout_seconds=1, api_key="k"
    )
    without_key = create_engine_client(
        "http://127.0.0.1:1", connect_timeout_seconds=1, read_timeout_seconds=1
    )

    assert with_key.headers["Authorization"] == "Bearer k"
    assert "Authorization" not in without_key.headers


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


async def test_cancelling_the_stream_closes_the_connection() -> None:
    disconnected = asyncio.Event()

    async def chat(request: Request) -> StreamingResponse:
        async def endless() -> AsyncIterator[bytes]:
            try:
                while True:
                    chunk = _delta({"content": "말 "})
                    yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode()
                    await asyncio.sleep(0.01)
            finally:
                disconnected.set()

        return StreamingResponse(endless(), media_type="text/event-stream")

    app = Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"])])
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    serving = asyncio.create_task(server.serve())
    try:
        while not server.started:
            await asyncio.sleep(0.01)

        client = create_engine_client(
            f"http://127.0.0.1:{port}", connect_timeout_seconds=2, read_timeout_seconds=2
        )
        async with client:
            engine = LlamaCppEngine(client=client, profile=make_profile())
            received = 0
            async with aclosing(engine.stream_chat(_REQUEST)) as stream:
                async for event in stream:
                    assert isinstance(event, TextDelta)
                    received += 1
                    if received == 3:
                        break

            # 받는 쪽이 그만두면 서버 쪽 생성도 곧 끊겨야 합니다(끼어들기).
            await asyncio.wait_for(disconnected.wait(), timeout=2)
    finally:
        server.should_exit = True
        await serving
