"""
@file test_answer_replay.py
@description "다시 말해 줘"와 "계속해"로 앞서 한 답을 다시 듣고 이어 듣는 흐름의 테스트(VR-13). 끊긴 답을 이어 말하면 기록도 들려준 데까지로 고쳐 적는지 봅니다.
@module backend.tests.test_answer_replay
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.speech_engines import Transcript
from backend.app.schemas.voice_status import EVENT_TURN, VoiceTurnView
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_phrases import NOTICE_NOTHING_TO_REPEAT, NOTICE_STOPPED
from backend.tests.chat_fakes import AnswerHold, ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink, FakeRecognizer, FakeSynthesizer
from harness.engines.scripted import text_script
from shared.config.settings import VoiceSettings
from shared.domain.voice import SpeechEndReason
from shared.protocol.host_link import (
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
    SpeechAudio,
    SpeechFinished,
    SpeechSegmentStarted,
    UtteranceAudio,
    UtteranceEnd,
    UtteranceStart,
    pack_audio,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_MIC_SAMPLE_RATE = 16_000
_MIC_CHUNK = b"\x01\x00" * 1600
_ANSWER = ("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다.")
_SPOKEN = ["첫 문장입니다.", "둘째 문장입니다.", "셋째 문장입니다."]


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def recognizer() -> FakeRecognizer:
    return FakeRecognizer()


@pytest.fixture
def synthesizer() -> FakeSynthesizer:
    return FakeSynthesizer()


@pytest.fixture
def summary_enabled() -> bool:
    """긴 답을 줄여서 말하게 할지. 문장이 나오는 대로 말하는 것을 보는 시험은 끄고 돕니다."""
    return True


@pytest.fixture
def app(
    db_engine: AsyncEngine,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    summary_enabled: bool,
) -> FastAPI:
    voice = VoiceSettings(summary_enabled=summary_enabled, _env_file=None)
    return create_app(
        build_test_settings(voice=voice),
        engine=db_engine,
        chat_engines=engines,
        recognizer=recognizer,
        synthesizer=synthesizer,
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


@pytest.fixture
async def agent(app: FastAPI) -> AsyncIterator[FakeAgentLink]:
    """백엔드에 붙어 자기소개까지 마친 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(app.state.host_connection_service.serve(link))
    await link.hello()
    yield link
    link.disconnect()
    await serving
    await app.state.voice_turn_service.aclose()
    await app.state.conversation_service.drain()


@pytest.fixture
def done_views(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> list[VoiceTurnView]:
    """화면으로 나간, 끝난 음성 턴의 알림을 차례로 모읍니다."""
    stream: StatusStreamService = app.state.status_stream_service
    views: list[VoiceTurnView] = []
    original = stream.publish

    def spy(name: str, payload: Any, *, keep: bool) -> None:
        if name == EVENT_TURN and payload.phase.value == "done":
            views.append(payload)
        original(name, payload, keep=keep)

    monkeypatch.setattr(stream, "publish", spy)
    return views


async def _new_conversation(client: httpx.AsyncClient) -> str:
    response = await client.post("/conversations")
    assert response.status_code == 201
    return str(response.json()["id"])


async def _messages(client: httpx.AsyncClient, conversation_id: str) -> list[tuple[Any, ...]]:
    """대화에 기록된 메시지를 (역할, 글, 끊김)으로 내줍니다."""
    body = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    return [(item["role"], item["text"], item["interrupted"]) for item in body["items"]]


async def _say(
    agent: FakeAgentLink, recognizer: FakeRecognizer, utterance_id: str, text: str
) -> None:
    """말 하나를 처음부터 끝까지 넘기고, 받아들였다는 답을 받습니다."""
    recognizer.results.append(Transcript(text=text))
    start = UtteranceStart(utterance_id=utterance_id, sample_rate=_MIC_SAMPLE_RATE)
    await agent.send(KIND_UTTERANCE_START, start)
    audio = UtteranceAudio(utterance_id=utterance_id, audio=pack_audio(_MIC_CHUNK))
    await agent.send(KIND_UTTERANCE_AUDIO, audio)
    await agent.send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id=utterance_id))
    result = await agent.expect(KIND_UTTERANCE_RESULT)
    assert result == {"utterance_id": utterance_id, "outcome": "accepted"}


async def _receive_speech(agent: FakeAgentLink) -> tuple[str, list[int]]:
    """말하기 하나를 `speech.end`까지 받아, 식별 값과 문장 번호를 내줍니다."""
    segments: list[int] = []
    while True:
        envelope = await agent.receive()
        if envelope.kind == KIND_SPEECH_END:
            return str(envelope.payload["speech_id"]), sorted(set(segments))
        assert envelope.kind == KIND_SPEECH_AUDIO
        segments.append(SpeechAudio.model_validate(envelope.payload).segment)


async def _play(
    app: FastAPI,
    agent: FakeAgentLink,
    *,
    until: int | None = None,
    reason: SpeechEndReason = SpeechEndReason.BARGE_IN,
) -> None:
    """
    말하기 하나를 받아 재생한 것으로 알립니다.

    @param until: 이 번호의 문장을 말하는 중에 끊깁니다. None이면 끝까지 들려줍니다.
    @param reason: 끊겼을 때의 까닭
    """
    speech_id, segments = await _receive_speech(agent)
    last = segments[-1] if until is None else until
    for segment in segments:
        if segment > last:
            break
        started = SpeechSegmentStarted(speech_id=speech_id, segment=segment)
        await agent.send(KIND_SPEECH_SEGMENT_STARTED, started)
    end_reason = SpeechEndReason.COMPLETED if until is None else reason
    await agent.send(KIND_SPEECH_FINISHED, SpeechFinished(speech_id=speech_id, reason=end_reason))
    await agent.sync()
    await app.state.voice_turn_service.drain()


async def test_repeat_says_the_last_answer_again_without_the_model(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_ANSWER))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "길게 말해 줘")
    await _play(app, agent)
    recorded = await _messages(client, conversation_id)

    await _say(agent, recognizer, "u2", "프라이데이, 다시 말해 줘.")
    await _play(app, agent)

    # 직전 답을 그대로 다시 들려주고(VR-13), 모델을 다시 부르지도 대화에 더 남기지도 않습니다.
    assert synthesizer.texts == _SPOKEN * 2
    assert len(engines.engines[0].requests) == 1
    assert await _messages(client, conversation_id) == recorded


async def test_repeat_without_an_answer_says_so(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    conversation_id = await _new_conversation(client)

    await _say(agent, recognizer, "u1", "다시 말해 줘")
    await _play(app, agent)

    assert synthesizer.texts == [NOTICE_NOTHING_TO_REPEAT]
    assert engines.engines == []
    assert await _messages(client, conversation_id) == []


async def test_repeat_after_a_typed_turn_reads_the_recorded_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("말로 한 답입니다."))
    engines.scripts.append(text_script("글로 한 답입니다."))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "말로 물음")
    await _play(app, agent)
    typed = await client.post(f"/conversations/{conversation_id}/turns", json={"text": "글로 물음"})
    assert typed.status_code == 200
    await app.state.conversation_service.drain()

    await _say(agent, recognizer, "u2", "다시 말해 줘")
    await _play(app, agent)

    # 그 뒤에 화면에서 받은 답이 직전 답입니다.
    assert synthesizer.texts == ["말로 한 답입니다.", "글로 한 답입니다."]


async def test_continue_resumes_a_cut_answer_from_the_cut_sentence(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    done_views: list[VoiceTurnView],
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_ANSWER))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "길게 말해 줘")
    # 둘째 문장을 말하는 중에 끼어들어 끊겼습니다.
    await _play(app, agent, until=1)
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "첫 문장입니다. 둘째 문장입니다. ", True),
    ]

    await _say(agent, recognizer, "u2", "계속해")
    await _play(app, agent)

    # 끊긴 문장부터 이어 말하고(VR-13), 모델은 다시 부르지 않습니다.
    assert synthesizer.texts == [*_SPOKEN, "둘째 문장입니다.", "셋째 문장입니다."]
    assert len(engines.engines[0].requests) == 1
    # 기록된 답은 끝까지 들려준 답으로 고쳐 적고, 끊겼다는 표시를 지웁니다(VR-19).
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "".join(_ANSWER), False),
    ]
    # 화면이 고친 기록을 다시 읽게, 그 턴이 끝났다고 한 번 더 알립니다.
    assert [(view.turn_index, view.user_text, view.answer_text) for view in done_views] == [
        (0, "길게 말해 줘", "".join(_ANSWER)),
        (0, "길게 말해 줘", "".join(_ANSWER)),
    ]


async def test_continue_that_is_cut_again_keeps_what_was_heard(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_ANSWER, " 넷째 문장입니다."))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "길게 말해 줘")
    await _play(app, agent, until=0)

    # 이어 말하다가 셋째 문장(이어 말하기의 셋째)에서 다시 끊깁니다.
    await _say(agent, recognizer, "u2", "계속해 줘")
    await _play(app, agent, until=2, reason=SpeechEndReason.STOPPED)
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "첫 문장입니다. 둘째 문장입니다. 셋째 문장입니다. ", True),
    ]

    # 다시 이어 말하면 끊긴 셋째 문장부터 끝까지 말합니다.
    synthesizer.texts.clear()
    await _say(agent, recognizer, "u3", "계속")
    await _play(app, agent)
    assert synthesizer.texts == ["셋째 문장입니다.", "넷째 문장입니다."]
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "첫 문장입니다. 둘째 문장입니다. 셋째 문장입니다. 넷째 문장입니다.", False),
    ]
    assert len(engines.engines[0].requests) == 1


async def test_continue_after_stopping_resumes_too(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_ANSWER))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "길게 말해 줘")
    await _play(app, agent, until=0)
    # "그만"이라고 해서 멈춘 답도 이어 들을 수 있습니다.
    await _say(agent, recognizer, "u2", "그만")
    await _play(app, agent)

    synthesizer.texts.clear()
    await _say(agent, recognizer, "u3", "이어서 말해 줘")
    await _play(app, agent)

    assert synthesizer.texts == _SPOKEN
    assert NOTICE_STOPPED not in synthesizer.texts
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "".join(_ANSWER), False),
    ]


async def test_continue_with_nothing_cut_goes_to_the_model(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("다 말했습니다."))
    engines.scripts.append(text_script("이어서 하겠습니다."))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "말해 줘")
    await _play(app, agent)

    # 끊긴 답이 없으면 "계속해"는 보통의 말입니다. 하던 일을 이어 하라는 뜻일 수 있습니다.
    await _say(agent, recognizer, "u2", "계속해")
    await _play(app, agent)

    assert (await _messages(client, conversation_id))[2:] == [
        ("user", "계속해", False),
        ("assistant", "이어서 하겠습니다.", False),
    ]


@pytest.mark.parametrize("summary_enabled", [False])
async def test_continue_after_a_cut_while_generating_goes_to_the_model(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_ANSWER))
    hold = AnswerHold(after_chunks=3)
    engines.holds.append(hold)
    engines.scripts.append(text_script("이어서 말할게요."))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "길게 말해 줘")
    await hold.reached.wait()
    first = SpeechAudio.model_validate(await agent.expect(KIND_SPEECH_AUDIO))
    await agent.expect(KIND_SPEECH_AUDIO)
    started = SpeechSegmentStarted(speech_id=first.speech_id, segment=0)
    await agent.send(KIND_SPEECH_SEGMENT_STARTED, started)
    finished = SpeechFinished(speech_id=first.speech_id, reason=SpeechEndReason.BARGE_IN)
    await agent.send(KIND_SPEECH_FINISHED, finished)
    await agent.sync()
    await app.state.voice_turn_service.drain()

    # 답을 다 만들기 전에 끊겼으면 남은 글이 없으므로, 모델이 이어서 답합니다.
    await _say(agent, recognizer, "u2", "계속해")
    await _play(app, agent)

    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "첫 문장입니다. ", True),
        ("user", "계속해", False),
        ("assistant", "이어서 말할게요.", False),
    ]


async def test_repeat_of_a_cut_answer_says_all_of_it_and_restores_the_record(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_ANSWER))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "길게 말해 줘")
    await _play(app, agent, until=0)

    # 다시 듣다가 둘째 문장에서 또 끊기면, 기록은 처음 끊긴 데 그대로입니다.
    synthesizer.texts.clear()
    await _say(agent, recognizer, "u2", "다시 말해 줘")
    await _play(app, agent, until=1)
    assert synthesizer.texts == _SPOKEN
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "첫 문장입니다. ", True),
    ]

    # 이어 들으면 다시 듣다 끊긴 둘째 문장부터 말하고, 끝까지 들었으므로 기록을 답 전체로 고칩니다.
    synthesizer.texts.clear()
    await _say(agent, recognizer, "u3", "계속해")
    await _play(app, agent)
    assert synthesizer.texts == ["둘째 문장입니다.", "셋째 문장입니다."]
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", False),
        ("assistant", "".join(_ANSWER), False),
    ]


# ── 줄여서 말한 답 ────────────────────────────────────────────

# 소리 내어 읽으면 기준(100자)을 넘는 답과, 모델이 한 번 더 줄인 말.
_LONG_ANSWER = (
    "설치는 세 단계로 이루어져 있고 모두 합쳐 십 분쯤 걸립니다. ",
    "먼저 공식 사이트에서 설치 파일을 내려받아 바탕 화면에 둡니다. ",
    "그다음 파일을 실행해 안내에 따라 설치할 폴더를 고릅니다. ",
    "마지막으로 PC를 다시 시작하면 설정이 모두 적용됩니다.",
)
_SUMMARY = ["설치는 세 단계이고 십 분쯤 걸립니다.", "파일을 받아 실행한 뒤 다시 시작하면 됩니다."]


async def test_repeat_of_a_summarized_answer_says_the_summary_again(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_LONG_ANSWER))
    engines.summary_scripts.append(text_script(" ".join(_SUMMARY)))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "어떻게 설치해?")
    await _play(app, agent)
    synthesizer.texts.clear()

    await _say(agent, recognizer, "u2", "다시 말해 줘")
    await _play(app, agent)

    # 글 대답 전체가 아니라 줄인 말을 다시 들려줍니다. 모델은 다시 부르지 않습니다.
    assert synthesizer.texts == _SUMMARY
    assert len(engines.summary_requests) == 1
    assert await _messages(client, conversation_id) == [
        ("user", "어떻게 설치해?", False),
        ("assistant", "".join(_LONG_ANSWER), False),
    ]


async def test_continue_resumes_a_cut_summary_and_leaves_the_record_alone(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    done_views: list[VoiceTurnView],
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_LONG_ANSWER))
    engines.summary_scripts.append(text_script(" ".join(_SUMMARY)))
    conversation_id = await _new_conversation(client)
    await _say(agent, recognizer, "u1", "어떻게 설치해?")
    # 줄인 말의 둘째 문장을 듣다가 끊깁니다.
    await _play(app, agent, until=1)
    synthesizer.texts.clear()
    done_views.clear()

    await _say(agent, recognizer, "u2", "계속해")
    await _play(app, agent)

    # 끊긴 문장부터 줄인 말을 이어 들려줍니다. 기록에는 글 대답 전체가 그대로라 고쳐 적지 않습니다.
    assert synthesizer.texts == _SUMMARY[1:]
    assert done_views == []
    assert await _messages(client, conversation_id) == [
        ("user", "어떻게 설치해?", False),
        ("assistant", "".join(_LONG_ANSWER), False),
    ]


async def test_repeat_of_a_long_typed_answer_says_a_summary(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_LONG_ANSWER))
    engines.summary_scripts.append(text_script(" ".join(_SUMMARY)))
    conversation_id = await _new_conversation(client)
    typed = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "어떻게 설치해?"}
    )
    assert typed.status_code == 200
    await app.state.conversation_service.drain()

    await _say(agent, recognizer, "u1", "다시 말해 줘")
    await _play(app, agent)
    await _say(agent, recognizer, "u2", "다시 말해 줘")
    await _play(app, agent)

    # 화면에서 글로 받은 긴 답도 줄인 말로 들려줍니다. 한 번 줄인 말은 다시 줄이지 않습니다.
    assert synthesizer.texts == [*_SUMMARY, *_SUMMARY]
    assert len(engines.summary_requests) == 1
    assert "".join(_LONG_ANSWER) in engines.summary_requests[0].messages[1].plain_text
