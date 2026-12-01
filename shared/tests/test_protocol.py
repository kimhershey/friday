"""
@file test_protocol.py
@description 내부 통신 규약(CMN-PROTO)의 봉투, 라우터, 서비스 토큰을 확인합니다.
@module shared.tests.test_protocol
"""

import json

import pytest
from pydantic import BaseModel

from shared.domain.voice import AUDIO_CHUNK_MAX_BYTES
from shared.protocol.envelope import PROTOCOL_VERSION, Envelope, ProtocolError
from shared.protocol.host_link import (
    KIND_HOST_HELLO,
    KIND_SPEECH_AUDIO,
    HostHello,
    SpeechAudio,
    UtteranceAudio,
    pack_audio,
)
from shared.protocol.router import MessageRouter, UnknownMessageKindError
from shared.protocol.service_token import (
    build_authorization_value,
    extract_bearer_token,
    generate_service_token,
    verify_service_token,
)


class _Note(BaseModel):
    text: str


def test_envelope_round_trip() -> None:
    hello = HostHello(agent_version="0.1.0", platform="win32", capabilities=["audio"])

    decoded = Envelope.decode(Envelope.wrap(KIND_HOST_HELLO, hello, reply_to="abc").encode())

    assert decoded.kind == KIND_HOST_HELLO
    assert decoded.version == PROTOCOL_VERSION
    assert decoded.reply_to == "abc"
    assert HostHello.model_validate(decoded.payload) == hello


def test_envelope_rejects_malformed_text() -> None:
    with pytest.raises(ProtocolError) as raised:
        Envelope.decode("not json")

    assert raised.value.code == "invalid_envelope"


def test_envelope_rejects_other_version() -> None:
    raw = json.dumps({"kind": "x", "version": PROTOCOL_VERSION + 1, "payload": {}})

    with pytest.raises(ProtocolError) as raised:
        Envelope.decode(raw)

    assert raised.value.code == "version_mismatch"


async def test_router_dispatches_to_registered_handler() -> None:
    received: list[tuple[str, str]] = []

    async def on_note(payload: _Note, _envelope: Envelope, context: str) -> None:
        received.append((payload.text, context))

    router: MessageRouter[str] = MessageRouter()
    router.register("note", _Note, on_note)

    await router.dispatch(Envelope.wrap("note", _Note(text="안녕")), "연결-1")

    assert received == [("안녕", "연결-1")]
    assert router.kinds == frozenset({"note"})


async def test_router_rejects_unknown_kind() -> None:
    router: MessageRouter[None] = MessageRouter()

    with pytest.raises(UnknownMessageKindError):
        await router.dispatch(Envelope(kind="nope"), None)


async def test_router_rejects_invalid_payload() -> None:
    async def on_note(_payload: _Note, _envelope: Envelope, _context: None) -> None:
        raise AssertionError("부르면 안 됩니다")

    router: MessageRouter[None] = MessageRouter()
    router.register("note", _Note, on_note)

    with pytest.raises(ProtocolError) as raised:
        await router.dispatch(Envelope(kind="note", payload={"text": 1}), None)

    assert raised.value.code == "invalid_payload"


def test_router_rejects_duplicate_registration() -> None:
    async def on_note(_payload: _Note, _envelope: Envelope, _context: None) -> None:
        return

    router: MessageRouter[None] = MessageRouter()
    router.register("note", _Note, on_note)

    with pytest.raises(ValueError, match="이미 등록된"):
        router.register("note", _Note, on_note)


def test_service_token_helpers() -> None:
    token = generate_service_token()

    assert len(token) >= 32
    assert extract_bearer_token(build_authorization_value(token)) == token
    assert verify_service_token(token, token)
    assert not verify_service_token(token + "x", token)
    assert not verify_service_token(None, token)


@pytest.mark.parametrize("value", [None, "", "Basic abc", "Bearer ", "bearer"])
def test_extract_bearer_token_rejects_other_shapes(value: str | None) -> None:
    assert extract_bearer_token(value) is None


def test_audio_travels_as_text_and_comes_back_as_bytes() -> None:
    audio = bytes(range(256)) * 2
    message = SpeechAudio(
        speech_id="s1", segment=0, sample_rate=24000, audio=pack_audio(audio), is_segment_end=True
    )

    raw = Envelope.wrap(KIND_SPEECH_AUDIO, message).encode()

    # 봉투는 JSON 글이라 소리를 base64로 적고, 받는 쪽에서 바이트로 풉니다.
    json.loads(raw)
    received = SpeechAudio.model_validate(Envelope.decode(raw).payload)
    assert received.audio == audio


@pytest.mark.parametrize("size", [0, AUDIO_CHUNK_MAX_BYTES + 1])
def test_audio_outside_the_size_limit_is_refused(size: int) -> None:
    with pytest.raises(ValueError, match="audio"):
        UtteranceAudio(utterance_id="u1", audio=pack_audio(bytes(size)))


def test_audio_that_is_not_base64_is_refused() -> None:
    with pytest.raises(ValueError, match="audio"):
        UtteranceAudio.model_validate({"utterance_id": "u1", "audio": "이것은 소리가 아님"})
