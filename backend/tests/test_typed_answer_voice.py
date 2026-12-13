"""
@file test_typed_answer_voice.py
@description 화면에 글로 물은 질문의 답을, 설정을 켜 두었을 때 소리 내어 읽는지 확인합니다(VR-20).
@module backend.tests.test_typed_answer_voice
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.conversations import (
    AnswerDeltaEvent,
    AnswerRestartedEvent,
    TurnCompletedEvent,
    TurnStreamEvent,
)
from backend.app.schemas.voice_output import VoiceOutputBody
from backend.app.services.typed_answer_voice_service import TypedAnswerVoiceService
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeAgentLink, FakeSynthesizer
from harness.engines.scripted import text_script
from shared.config.settings import VoiceSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.tables.settings import SettingRow
from shared.domain.voice import ListeningState, SpeechEndReason
from shared.protocol.host_link import (
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_SPEECH_STOP,
    KIND_VOICE_LISTENING,
    SpeechFinished,
    SpeechSegmentStarted,
    VoiceListening,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


@pytest.fixture(autouse=True)
async def clean_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """말하는 방식의 설정을 앞뒤로 지웁니다. 테스트는 DB 하나를 함께 씁니다."""
    factory = create_session_factory(db_engine)
    clear = delete(SettingRow).where(SettingRow.key.like("voice_output.%"))
    async with session_scope(factory) as session:
        await session.execute(clear)
    yield
    async with session_scope(factory) as session:
        await session.execute(clear)


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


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
    synthesizer: FakeSynthesizer,
    summary_enabled: bool,
) -> FastAPI:
    voice = VoiceSettings(summary_enabled=summary_enabled, _env_file=None)
    return create_app(
        build_test_settings(voice=voice),
        engine=db_engine,
        chat_engines=engines,
        synthesizer=synthesizer,
    )


@pytest.fixture
def reader(app: FastAPI) -> TypedAnswerVoiceService:
    service: TypedAnswerVoiceService = app.state.typed_answer_voice_service
    return service


@pytest.fixture
async def agent(app: FastAPI) -> AsyncIterator[FakeAgentLink]:
    """백엔드에 붙어, 호출어를 기다리는 중이라고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(app.state.host_connection_service.serve(link))
    await link.hello()
    await _listening(link, ListeningState.STANDBY)
    yield link
    link.disconnect()
    await serving


async def _listening(agent: FakeAgentLink, state: ListeningState) -> None:
    await agent.send(KIND_VOICE_LISTENING, VoiceListening(state=state))
    await agent.sync()


async def _turn_on(app: FastAPI) -> None:
    await app.state.voice_output_service.update_settings(VoiceOutputBody(reads_typed_answers=True))


async def _answer(*sentences: str) -> AsyncGenerator[TurnStreamEvent]:
    """문장을 차례로 내는 턴의 사건."""
    for sentence in sentences:
        yield AnswerDeltaEvent(text=sentence)
    yield TurnCompletedEvent(outcome="completed", stop_reason="end_turn")


async def _pass_through(
    reader: TypedAnswerVoiceService, events: AsyncGenerator[TurnStreamEvent]
) -> list[str]:
    """사건을 끝까지 흘려보내고, 지나간 사건의 종류를 내줍니다."""
    async with aclosing(reader.read_aloud(events)) as stream:
        return [event.type async for event in stream]


async def _receive_until(agent: FakeAgentLink, kind: str) -> list[str]:
    """그 종류의 메시지가 올 때까지 받고, 받은 메시지의 종류를 내줍니다. 오지 않으면 실패합니다."""
    kinds: list[str] = []
    while kind not in kinds:
        kinds.append((await agent.receive()).kind)
    return kinds


async def _play(agent: FakeAgentLink) -> None:
    """말하기 하나를 받아 끝까지 재생한 것으로 알립니다."""
    segments: set[int] = set()
    while True:
        envelope = await agent.receive()
        if envelope.kind == KIND_SPEECH_END:
            break
        assert envelope.kind == KIND_SPEECH_AUDIO
        segments.add(int(envelope.payload["segment"]))
    speech_id = str(envelope.payload["speech_id"])
    for segment in sorted(segments):
        started = SpeechSegmentStarted(speech_id=speech_id, segment=segment)
        await agent.send(KIND_SPEECH_SEGMENT_STARTED, started)
    finished = SpeechFinished(speech_id=speech_id, reason=SpeechEndReason.COMPLETED)
    await agent.send(KIND_SPEECH_FINISHED, finished)
    await agent.sync()


# ── 읽을지 말지 ────────────────────────────────────────────


async def test_a_typed_answer_is_not_read_until_it_is_turned_on(
    reader: TypedAnswerVoiceService, agent: FakeAgentLink, synthesizer: FakeSynthesizer
) -> None:
    kinds = await _pass_through(reader, _answer("안녕하세요. ", "무엇을 도와드릴까요?"))
    await agent.sync()

    assert kinds == ["answer.delta", "answer.delta", "turn.completed"]
    assert synthesizer.texts == []


async def test_a_typed_answer_is_read_sentence_by_sentence_when_turned_on(
    app: FastAPI,
    reader: TypedAnswerVoiceService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
) -> None:
    await _turn_on(app)

    kinds = await _pass_through(reader, _answer("안녕하세요. ", "무엇을 도와드릴까요?"))
    await _play(agent)

    # 화면으로 가는 사건은 그대로이고, 답은 문장마다 소리로 만들어 보냅니다.
    assert kinds == ["answer.delta", "answer.delta", "turn.completed"]
    assert synthesizer.texts == ["안녕하세요.", "무엇을 도와드릴까요?"]


async def test_nothing_is_read_without_the_host_agent(
    app: FastAPI, reader: TypedAnswerVoiceService, synthesizer: FakeSynthesizer
) -> None:
    await _turn_on(app)

    kinds = await _pass_through(reader, _answer("안녕하세요."))

    assert kinds == ["answer.delta", "turn.completed"]
    assert synthesizer.texts == []


async def test_nothing_is_read_while_the_user_is_talking(
    app: FastAPI,
    reader: TypedAnswerVoiceService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
) -> None:
    await _turn_on(app)
    await _listening(agent, ListeningState.LISTENING)

    await _pass_through(reader, _answer("안녕하세요."))
    await agent.sync()

    assert synthesizer.texts == []


async def test_an_answer_with_nothing_to_say_opens_no_speech(
    app: FastAPI, reader: TypedAnswerVoiceService, agent: FakeAgentLink
) -> None:
    await _turn_on(app)

    kinds = await _pass_through(reader, _answer())
    await agent.sync()

    assert kinds == ["turn.completed"]
    assert agent.pending_kinds() == []


# ── 다시 만든 답, 멈춘 답 ──────────────────────────────────────


async def test_sentences_of_a_restarted_answer_are_dropped(
    app: FastAPI,
    reader: TypedAnswerVoiceService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
) -> None:
    await _turn_on(app)

    async def restarted() -> AsyncGenerator[TurnStreamEvent]:
        yield AnswerDeltaEvent(text="처음 만든 답이에요. ")
        yield AnswerRestartedEvent()
        yield AnswerDeltaEvent(text="다시 만든 답이에요.")
        yield TurnCompletedEvent(outcome="completed", stop_reason="end_turn")

    await _pass_through(reader, restarted())
    await _play(agent)

    assert synthesizer.texts == ["다시 만든 답이에요."]


@pytest.mark.parametrize("summary_enabled", [False])
async def test_stopping_the_answer_on_the_screen_stops_the_reading(
    app: FastAPI, reader: TypedAnswerVoiceService, agent: FakeAgentLink
) -> None:
    await _turn_on(app)

    # 화면에서 답을 멈추면 사건의 흐름이 도중에 닫힙니다.
    stream = reader.read_aloud(_answer("첫 문장이에요. ", "둘째 문장이에요."))
    assert (await anext(stream)).type == "answer.delta"
    assert (await anext(stream)).type == "answer.delta"
    await stream.aclose()

    assert KIND_SPEECH_STOP in await _receive_until(agent, KIND_SPEECH_STOP)


async def test_an_answer_stopped_on_the_screen_is_not_read_when_answers_are_held(
    app: FastAPI,
    reader: TypedAnswerVoiceService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
) -> None:
    await _turn_on(app)

    # 긴 답을 줄여 말하게 되어 있으면 답이 끝난 뒤에 읽으므로, 도중에 멈춘 답은 읽지 않습니다.
    stream = reader.read_aloud(_answer("첫 문장이에요. ", "둘째 문장이에요."))
    assert (await anext(stream)).type == "answer.delta"
    await stream.aclose()
    await agent.sync()

    assert agent.pending_kinds() == []
    assert synthesizer.texts == []


async def test_the_next_answer_stops_the_one_still_being_read(
    app: FastAPI,
    reader: TypedAnswerVoiceService,
    agent: FakeAgentLink,
    synthesizer: FakeSynthesizer,
) -> None:
    await _turn_on(app)
    await _pass_through(reader, _answer("첫 답이에요."))
    await _receive_until(agent, KIND_SPEECH_END)

    # 첫 답을 다 읽기 전에 다음 질문의 답이 옵니다. 읽던 것을 멈추고 새 답을 읽습니다.
    await _pass_through(reader, _answer("둘째 답이에요."))
    await _receive_until(agent, KIND_SPEECH_STOP)
    await _play(agent)

    assert synthesizer.texts == ["첫 답이에요.", "둘째 답이에요."]


# ── 화면의 대화로 묻기 ────────────────────────────────────────


async def test_a_question_typed_on_the_screen_is_answered_aloud(
    app: FastAPI,
    agent: FakeAgentLink,
    engines: ScriptedEngines,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.extend([text_script("안녕하세요. ", "무엇을 도와드릴까요?")])
    await _turn_on(app)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as client:
        conversation_id = (await client.post("/conversations")).json()["id"]
        path = f"/conversations/{conversation_id}/turns"
        response = await client.post(path, json={"text": "안녕, 프라이데이"})
        messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()

    assert response.status_code == 200
    await _play(agent)
    await app.state.conversation_service.drain()

    # 소리 내어 읽고, 기록에는 화면의 답이 그대로 남습니다.
    assert synthesizer.texts == ["안녕하세요.", "무엇을 도와드릴까요?"]
    assert [item["text"] for item in messages["items"]][-1] == "안녕하세요. 무엇을 도와드릴까요?"


# 소리 내어 읽으면 기준(100자)을 넘는 답.
_LONG_ANSWER = (
    "설치는 세 단계로 이루어져 있고 모두 합쳐 십 분쯤 걸립니다. ",
    "먼저 공식 사이트에서 설치 파일을 내려받아 바탕 화면에 둡니다. ",
    "그다음 파일을 실행해 안내에 따라 설치할 폴더를 고릅니다. ",
    "마지막으로 PC를 다시 시작하면 설정이 모두 적용됩니다.",
)


async def test_a_long_typed_answer_is_read_as_a_summary(
    app: FastAPI,
    agent: FakeAgentLink,
    engines: ScriptedEngines,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_LONG_ANSWER))
    engines.summary_scripts.append(text_script("설치는 세 단계이고 십 분쯤 걸립니다."))
    await _turn_on(app)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as client:
        conversation_id = (await client.post("/conversations")).json()["id"]
        path = f"/conversations/{conversation_id}/turns"
        response = await client.post(path, json={"text": "어떻게 설치해?"})
        messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()

    assert response.status_code == 200
    await _play(agent)
    await app.state.conversation_service.drain()

    # 모델이 한 번 더 줄인 말만 읽고, 화면과 기록에는 답 전체가 그대로 남습니다.
    assert synthesizer.texts == ["설치는 세 단계이고 십 분쯤 걸립니다."]
    assert "어떻게 설치해?" in engines.summary_requests[0].messages[1].plain_text
    assert [item["text"] for item in messages["items"]][-1] == "".join(_LONG_ANSWER)
