"""
@file test_voice_turns.py
@description 음성 턴(SVC-VOICE)을 실제 PostgreSQL, 대본대로 답하는 엔진, 시험용 음성 인식·합성으로 확인합니다.
@module backend.tests.test_voice_turns

테스트가 호스트 에이전트 노릇을 합니다. 말을 넘기고, 백엔드가 보낸 음성을 받아 재생 진행을 알립니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.speech_engines import SpeechEngineError, Transcript
from backend.app.schemas.voice_status import (
    EVENT_SPEECH_OUTPUT,
    EVENT_TURN,
    SpeechOutputStatus,
    VoiceTurnView,
)
from backend.app.services.alarm_phrases import NOTICE_DISMISSED
from backend.app.services.display_service import VISUAL_CONTENT_KEY, DisplayService
from backend.app.services.notice_voice_service import NoticeVoiceService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_phrases import (
    NOTICE_MINIMAL_MODE,
    NOTICE_MORE_ON_SCREEN,
    NOTICE_NO_ANSWER,
    NOTICE_NOT_HEARD,
    NOTICE_NOT_HEARD_USE_SCREEN,
    NOTICE_ON_SCREEN,
    NOTICE_SENSITIVE_HIDDEN,
    NOTICE_STOPPED,
    notice_for_error,
)
from backend.app.services.voice_session_service import VoiceSessionService
from backend.tests.chat_fakes import AnswerHold, ScriptedEngines, assign_model, clear_slot
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import (
    BYTES_PER_CHARACTER,
    SYNTHESIS_SAMPLE_RATE,
    FakeAgentLink,
    FakeRecognizer,
    FakeSynthesizer,
)
from harness.engines.errors import EngineUnavailableError
from harness.engines.scripted import text_script
from shared.config.settings import VoiceSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.db.tables.settings import SettingRow
from shared.domain.display import ScreenMode, VisualContentAction
from shared.domain.operating_mode import OPERATING_MODE_SETTING_KEY
from shared.domain.schedules import RunStatus
from shared.domain.voice import (
    AUDIO_CHUNK_MAX_BYTES,
    ListeningState,
    SpeechEndReason,
    VoiceState,
)
from shared.protocol.host_link import (
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_SPEECH_STOP,
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_CANCEL,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
    KIND_VOICE_LISTENING,
    KIND_VOICE_STOP,
    SpeechAudio,
    SpeechFinished,
    SpeechSegmentStarted,
    UtteranceAudio,
    UtteranceCancel,
    UtteranceEnd,
    UtteranceStart,
    VoiceListening,
    VoiceStop,
    pack_audio,
)
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_MIC_SAMPLE_RATE = 16_000
# 0.1초 분량의 마이크 소리.
_MIC_CHUNK = b"\x01\x00" * 1600
_MAX_UTTERANCE_SECONDS = 1.0
_PLAYBACK_MARGIN_SECONDS = 0.3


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
    tmp_path: Path,
    summary_enabled: bool,
) -> FastAPI:
    voice = VoiceSettings(
        max_utterance_seconds=_MAX_UTTERANCE_SECONDS,
        playback_margin_seconds=_PLAYBACK_MARGIN_SECONDS,
        summary_enabled=summary_enabled,
        _env_file=None,
    )
    return create_app(
        build_test_settings(voice=voice),
        engine=db_engine,
        chat_engines=engines,
        recognizer=recognizer,
        synthesizer=synthesizer,
        # 미리 만든 안내 음성이 다른 시험으로 새지 않게, 시험마다 빈 저장소를 씁니다.
        storage=LocalFileStorage(tmp_path),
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
    # 하던 음성 턴과, 답 뒤에 도는 일(요약, 기억)이 DB를 닫기 전에 끝나게 합니다.
    await app.state.voice_turn_service.aclose()
    await app.state.conversation_service.drain()


@pytest.fixture
def turn_views(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> list[VoiceTurnView]:
    """화면으로 나간 음성 턴의 모습을 차례로 모읍니다."""
    stream: StatusStreamService = app.state.status_stream_service
    views: list[VoiceTurnView] = []
    original = stream.publish

    def spy(name: str, payload: Any, *, keep: bool) -> None:
        if name == EVENT_TURN:
            views.append(payload)
        original(name, payload, keep=keep)

    monkeypatch.setattr(stream, "publish", spy)
    return views


@pytest.fixture
def output_views(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> list[SpeechOutputStatus]:
    """화면으로 나간, 음성을 만들 수 있는지의 알림을 차례로 모읍니다."""
    stream: StatusStreamService = app.state.status_stream_service
    views: list[SpeechOutputStatus] = []
    original = stream.publish

    def spy(name: str, payload: Any, *, keep: bool) -> None:
        if name == EVENT_SPEECH_OUTPUT:
            assert keep
            views.append(payload)
        original(name, payload, keep=keep)

    monkeypatch.setattr(stream, "publish", spy)
    return views


def _state(app: FastAPI) -> VoiceState:
    """지금 화면에 알리는 음성 상태. 함수로 읽어, 타입 검사기가 앞선 확인의 값으로 좁혀 보지 않게 합니다."""
    voice: VoiceSessionService = app.state.voice_session_service
    return voice.status.state


async def _new_conversation(client: httpx.AsyncClient) -> str:
    """새 대화를 만듭니다. 가장 최근에 쓴 대화가 되므로 말로 온 입력이 여기에 붙습니다."""
    response = await client.post("/conversations")
    assert response.status_code == 201
    return str(response.json()["id"])


async def _messages(client: httpx.AsyncClient, conversation_id: str) -> list[tuple[Any, ...]]:
    """대화에 기록된 메시지를 (역할, 글, 출처, 끊김)으로 내줍니다."""
    body = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    return [
        (item["role"], item["text"], item["source"], item["interrupted"]) for item in body["items"]
    ]


async def _listening(
    agent: FakeAgentLink, state: ListeningState, follow_up_seconds: float | None = None
) -> None:
    payload = VoiceListening(state=state, follow_up_seconds=follow_up_seconds)
    await agent.send(KIND_VOICE_LISTENING, payload)
    await agent.sync()


async def _say(agent: FakeAgentLink, utterance_id: str, *, chunks: int = 2) -> None:
    """말 하나를 처음부터 끝까지 넘깁니다."""
    start = UtteranceStart(utterance_id=utterance_id, sample_rate=_MIC_SAMPLE_RATE)
    await agent.send(KIND_UTTERANCE_START, start)
    for _ in range(chunks):
        audio = UtteranceAudio(utterance_id=utterance_id, audio=pack_audio(_MIC_CHUNK))
        await agent.send(KIND_UTTERANCE_AUDIO, audio)
    await agent.send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id=utterance_id))


async def _accepted(agent: FakeAgentLink, utterance_id: str) -> None:
    result = await agent.expect(KIND_UTTERANCE_RESULT)
    assert result == {"utterance_id": utterance_id, "outcome": "accepted"}


async def _receive_speech(agent: FakeAgentLink) -> tuple[str, list[SpeechAudio], dict[str, Any]]:
    """말하기 하나의 음성 조각을 `speech.end`까지 받습니다."""
    pieces: list[SpeechAudio] = []
    while True:
        envelope = await agent.receive()
        if envelope.kind == KIND_SPEECH_END:
            return str(envelope.payload["speech_id"]), pieces, envelope.payload
        assert envelope.kind == KIND_SPEECH_AUDIO
        pieces.append(SpeechAudio.model_validate(envelope.payload))


async def _started(agent: FakeAgentLink, speech_id: str, segment: int) -> None:
    started = SpeechSegmentStarted(speech_id=speech_id, segment=segment)
    await agent.send(KIND_SPEECH_SEGMENT_STARTED, started)
    await agent.sync()


async def _finished(agent: FakeAgentLink, speech_id: str, reason: SpeechEndReason) -> None:
    await agent.send(KIND_SPEECH_FINISHED, SpeechFinished(speech_id=speech_id, reason=reason))
    await agent.sync()


async def _play_to_the_end(agent: FakeAgentLink) -> list[SpeechAudio]:
    """말하기 하나를 받아 끝까지 재생한 것으로 알립니다."""
    speech_id, pieces, _end = await _receive_speech(agent)
    for segment in sorted({piece.segment for piece in pieces}):
        await _started(agent, speech_id, segment)
    await _finished(agent, speech_id, SpeechEndReason.COMPLETED)
    return pieces


async def test_spoken_question_is_answered_aloud_sentence_by_sentence(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    turn_views: list[VoiceTurnView],
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("지금은 **세 시**예요. ", "회의는 네 시에 있어요."))
    recognizer.results.append(Transcript(text=" 지금 몇 시야? ", confidence=0.9))
    conversation_id = await _new_conversation(client)

    # 호출되어 말을 듣습니다. 말이 끝나면 답을 만드는 동안 생각하는 중입니다.
    await _listening(agent, ListeningState.LISTENING)
    assert _state(app) is VoiceState.LISTENING
    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, pieces, end = await _receive_speech(agent)
    assert _state(app) is VoiceState.THINKING
    assert end == {"speech_id": speech_id, "has_failed": False, "follow_up_seconds": None}

    # 음성은 문장마다 하나씩 오고, 꾸밈 기호는 읽지 않습니다.
    assert synthesizer.texts == ["지금은 세 시예요.", "회의는 네 시에 있어요."]
    assert [(piece.segment, piece.is_segment_end) for piece in pieces] == [(0, True), (1, True)]
    assert [piece.sample_rate for piece in pieces] == [SYNTHESIS_SAMPLE_RATE] * 2
    assert len(pieces[0].audio) == len("지금은 세 시예요.") * BYTES_PER_CHARACTER

    # 첫 소리가 나면 말하는 중이고, 재생이 끝나면 호스트 에이전트가 알린 후속 대기로 돌아갑니다.
    await _started(agent, speech_id, 0)
    assert _state(app) is VoiceState.SPEAKING
    await _started(agent, speech_id, 1)
    await _listening(agent, ListeningState.FOLLOW_UP, 8)
    assert _state(app) is VoiceState.SPEAKING
    await _finished(agent, speech_id, SpeechEndReason.COMPLETED)
    await app.state.voice_turn_service.drain()
    assert _state(app) is VoiceState.LISTENING
    voice: VoiceSessionService = app.state.voice_session_service
    assert voice.status.follow_up_seconds == 8

    # 들은 소리는 그대로 음성 인식으로 갔고, 턴은 음성 입력으로 돌았습니다.
    assert recognizer.heard == [(_MIC_CHUNK * 2, _MIC_SAMPLE_RATE)]
    request = engines.engines[0].requests[0]
    assert "입력: 음성" in request.messages[-1].text
    assert await _messages(client, conversation_id) == [
        ("user", "지금 몇 시야?", "voice", False),
        # 답에 섞여 나온 마크다운의 강조 표시는 지워서 남깁니다.
        ("assistant", "지금은 세 시예요. 회의는 네 시에 있어요.", "model", False),
    ]

    # 화면에는 들은 말, 나오는 답, 끝난 턴이 차례로 나갔습니다.
    assert [(view.phase.value, view.answer_text) for view in turn_views] == [
        ("heard", ""),
        ("answering", "지금은 세 시예요. "),
        ("answering", "지금은 세 시예요. 회의는 네 시에 있어요."),
        ("done", "지금은 세 시예요. 회의는 네 시에 있어요."),
    ]
    assert {str(view.conversation_id) for view in turn_views} == {conversation_id}
    assert {view.user_text for view in turn_views} == {"지금 몇 시야?"}


@pytest.mark.parametrize("summary_enabled", [False])
async def test_first_sentence_is_sent_before_the_answer_is_complete(
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다."))
    # 모델이 둘째 조각을 보낸 뒤에 멈춰 섭니다(첫 문장만 완성된 상태).
    hold = AnswerHold(after_chunks=2)
    engines.holds.append(hold)
    recognizer.results.append(Transcript(text="길게 말해 줘"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await hold.reached.wait()

    # 답이 다 만들어지기 전에 첫 문장의 음성이 먼저 옵니다(VO-04).
    first = SpeechAudio.model_validate(await agent.expect(KIND_SPEECH_AUDIO))
    assert first.segment == 0
    assert agent.pending_kinds() == []

    hold.release.set()
    rest = await _play_to_the_end(agent)
    assert [piece.segment for piece in rest] == [1, 2]


async def test_noise_is_ignored_without_an_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
) -> None:
    recognizer.results.append(Transcript(text="   "))
    conversation_id = await _new_conversation(client)

    await _listening(agent, ListeningState.LISTENING)
    await _say(agent, "u1")

    # 알아들은 글이 없으면 입력으로 세지 않습니다. 답도 음성도 없습니다(VR-01).
    result = await agent.expect(KIND_UTTERANCE_RESULT)
    assert result == {"utterance_id": "u1", "outcome": "ignored"}
    await app.state.voice_turn_service.drain()
    assert agent.pending_kinds() == []
    assert synthesizer.texts == []
    assert _state(app) is VoiceState.LISTENING
    assert await _messages(client, conversation_id) == []


@pytest.mark.parametrize(
    ("heard", "outcome"),
    [
        ("시청해 주셔서 감사합니다.", "ignored"),
        ("(음악)", "ignored"),
        ("프라이데이, 구독과 좋아요 부탁드립니다.", "called"),
    ],
)
async def test_words_made_up_from_noise_are_not_answered(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    heard: str,
    outcome: str,
) -> None:
    recognizer.results.append(Transcript(text=heard))
    conversation_id = await _new_conversation(client)

    await _listening(agent, ListeningState.LISTENING)
    await _say(agent, "u1")

    # 음성 인식이 잡음에서 지어낸 글은 입력으로 세지 않습니다. 부르는 이름이 함께 들렸으면 호출로만 봅니다.
    result = await agent.expect(KIND_UTTERANCE_RESULT)
    assert result == {"utterance_id": "u1", "outcome": outcome}
    await app.state.voice_turn_service.drain()
    assert agent.pending_kinds() == []
    assert synthesizer.texts == []
    assert await _messages(client, conversation_id) == []


async def test_only_the_call_name_is_a_call_without_an_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
) -> None:
    recognizer.results.append(Transcript(text="프라이데이."))
    conversation_id = await _new_conversation(client)

    await _listening(agent, ListeningState.LISTENING)
    await _say(agent, "u1")

    # 부르기만 한 말은 모델에 넘기지 않습니다. 에이전트가 호출로 보고 이어서 듣습니다.
    result = await agent.expect(KIND_UTTERANCE_RESULT)
    assert result == {"utterance_id": "u1", "outcome": "called"}
    await app.state.voice_turn_service.drain()
    assert agent.pending_kinds() == []
    assert synthesizer.texts == []
    assert await _messages(client, conversation_id) == []


async def test_barge_in_after_the_answer_is_generated_keeps_what_was_spoken(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다."))
    recognizer.results.append(Transcript(text="길게 말해 줘"))
    conversation_id = await _new_conversation(client)
    await _listening(agent, ListeningState.STANDBY)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, pieces, _end = await _receive_speech(agent)
    assert len(pieces) == 3

    # 둘째 문장을 말하는 중에 사용자가 말을 시작해, 호스트 에이전트가 재생을 멈췄습니다(VO-05).
    await _started(agent, speech_id, 0)
    await _started(agent, speech_id, 1)
    await _finished(agent, speech_id, SpeechEndReason.BARGE_IN)
    await app.state.voice_turn_service.drain()

    # 소리 내기 시작한 문장까지만 끊긴 답으로 남습니다(VR-19).
    assert _state(app) is VoiceState.IDLE
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. 둘째 문장입니다. ", "model", True),
    ]


@pytest.mark.parametrize("summary_enabled", [False])
async def test_barge_in_while_generating_stops_the_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다."))
    hold = AnswerHold(after_chunks=3)
    engines.holds.append(hold)
    recognizer.results.append(Transcript(text="길게 말해 줘"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await hold.reached.wait()
    first = SpeechAudio.model_validate(await agent.expect(KIND_SPEECH_AUDIO))
    await agent.expect(KIND_SPEECH_AUDIO)

    # 모델이 아직 답을 만드는 중에 끼어듭니다. 첫 문장만 소리 냈습니다.
    await _started(agent, first.speech_id, 0)
    await _finished(agent, first.speech_id, SpeechEndReason.BARGE_IN)
    await app.state.voice_turn_service.drain()

    # 만들던 답은 그만두고, 소리 낸 첫 문장만 남습니다. 셋째 문장은 음성으로 만들지 않았습니다.
    assert synthesizer.texts == ["첫 문장입니다.", "둘째 문장입니다."]
    assert agent.pending_kinds() == []
    assert await _messages(client, conversation_id) == [
        ("user", "길게 말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. ", "model", True),
    ]

    # 끼어든 말에는 바로 답할 수 있습니다.
    engines.scripts.append(text_script("네, 짧게 말할게요."))
    recognizer.results.append(Transcript(text="짧게"))
    await _say(agent, "u2")
    await _accepted(agent, "u2")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()
    assert (await _messages(client, conversation_id))[2:] == [
        ("user", "짧게", "voice", False),
        ("assistant", "네, 짧게 말할게요.", "model", False),
    ]


async def test_new_utterance_stops_the_speech_that_is_still_playing(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다."))
    recognizer.results.extend([Transcript(text="말해 줘"), Transcript(text="")])
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, _pieces, _end = await _receive_speech(agent)
    await _started(agent, speech_id, 0)

    # 재생이 끝났다는 알림 없이 새 말이 시작되면, 백엔드가 재생을 멈추라고 알립니다.
    await _say(agent, "u2")
    assert await agent.expect(KIND_SPEECH_STOP) == {"speech_id": speech_id}
    assert (await agent.expect(KIND_UTTERANCE_RESULT))["outcome"] == "ignored"
    await app.state.voice_turn_service.drain()

    assert await _messages(client, conversation_id) == [
        ("user", "말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. ", "model", True),
    ]


async def test_stop_button_stops_the_speech(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다."))
    recognizer.results.append(Transcript(text="말해 줘"))
    conversation_id = await _new_conversation(client)
    await _listening(agent, ListeningState.STANDBY)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, _pieces, _end = await _receive_speech(agent)
    await _started(agent, speech_id, 0)
    assert _state(app) is VoiceState.SPEAKING

    # 화면의 정지 단추입니다(AG-03). 하던 것이 없을 때 눌러도 됩니다.
    assert (await client.post("/voice-session/stop")).status_code == 204
    assert await agent.expect(KIND_SPEECH_STOP) == {"speech_id": speech_id}
    await app.state.voice_turn_service.drain()
    assert _state(app) is VoiceState.IDLE
    assert (await client.post("/voice-session/stop")).status_code == 204

    # 호스트 에이전트가 뒤늦게 알리는 재생 끝은 그냥 넘깁니다.
    await _finished(agent, speech_id, SpeechEndReason.STOPPED)
    assert await _messages(client, conversation_id) == [
        ("user", "말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. ", "model", True),
    ]


async def test_emergency_stop_on_the_pc_stops_the_speech(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다."))
    recognizer.results.append(Transcript(text="말해 줘"))
    conversation_id = await _new_conversation(client)
    await _listening(agent, ListeningState.STANDBY)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, _pieces, _end = await _receive_speech(agent)
    await _started(agent, speech_id, 0)
    assert _state(app) is VoiceState.SPEAKING

    # 호스트 에이전트의 긴급 정지 단축키입니다(NF-11). 화면의 정지 단추와 같은 길로 멈춥니다.
    await agent.send(KIND_VOICE_STOP, VoiceStop())
    assert await agent.expect(KIND_SPEECH_STOP) == {"speech_id": speech_id}
    await app.state.voice_turn_service.drain()
    assert _state(app) is VoiceState.IDLE

    await _finished(agent, speech_id, SpeechEndReason.STOPPED)
    assert await _messages(client, conversation_id) == [
        ("user", "말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. ", "model", True),
    ]


async def test_stop_requires_the_web_service_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        response = await anonymous.post("/voice-session/stop")

    assert response.status_code == 401


async def test_stop_command_is_not_sent_to_the_model(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    recognizer.results.append(Transcript(text="프라이데이, 그만!"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 멈춤 명령에는 짧게 답만 하고(VR-21), 모델을 부르지도 대화에 남기지도 않습니다.
    assert synthesizer.texts == [NOTICE_STOPPED]
    assert engines.engines == []
    assert await _messages(client, conversation_id) == []


async def test_an_answer_to_a_ringing_alarm_turns_it_off_without_the_model(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    factory = create_session_factory(db_engine)
    now = datetime.now(UTC)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
        run = await SchedulesRepository(session).add_run(
            ScheduleRunRow(
                kind="alarm",
                title="기상",
                expected_at=now,
                ring_at=now,
                status=RunStatus.RINGING.value,
            )
        )
    recognizer.results.append(Transcript(text="프라이데이, 그만!"))
    conversation_id = await _new_conversation(client)

    try:
        await _say(agent, "u1")
        await _accepted(agent, "u1")
        await _play_to_the_end(agent)
        await app.state.voice_turn_service.drain()

        # 알람이 울리는 동안의 "그만"은 알람을 끄라는 말입니다(SC-02). 모델을 부르지 않습니다.
        assert synthesizer.texts == [NOTICE_DISMISSED]
        assert engines.engines == []
        assert await _messages(client, conversation_id) == []
        async with session_scope(factory) as session:
            answered = await SchedulesRepository(session).get_run(run.id)
            assert answered is not None
            assert answered.status == RunStatus.DISMISSED.value
    finally:
        async with session_scope(factory) as session:
            await session.execute(delete(ScheduleRunRow))


async def test_failed_synthesis_is_retried_once(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("네, 알겠습니다."))
    recognizer.results.append(Transcript(text="부탁해"))
    synthesizer.failures_left = 1
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    pieces = await _play_to_the_end(agent)

    # 한 번 실패하면 다시 만들어 보냅니다(VR-18).
    assert synthesizer.texts == ["네, 알겠습니다.", "네, 알겠습니다."]
    assert len(pieces) == 1


async def test_answer_stays_on_screen_when_synthesis_keeps_failing(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다."))
    recognizer.results.append(Transcript(text="말해 줘"))
    synthesizer.failures_left = 2
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, pieces, end = await _receive_speech(agent)

    # 두 번 해도 안 되면 음성 없이 끝내고, 호스트 에이전트가 안내음을 내게 알립니다(VR-18).
    assert pieces == []
    assert end == {"speech_id": speech_id, "has_failed": True, "follow_up_seconds": None}
    assert synthesizer.texts == ["첫 문장입니다.", "첫 문장입니다."]
    await _finished(agent, speech_id, SpeechEndReason.COMPLETED)
    await app.state.voice_turn_service.drain()

    # 답은 화면에 보였으므로 끊긴 답으로 적지 않습니다.
    assert await _messages(client, conversation_id) == [
        ("user", "말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. 둘째 문장입니다.", "model", False),
    ]


async def test_the_screen_is_told_while_speech_cannot_be_made(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
    output_views: list[SpeechOutputStatus],
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 답입니다."))
    engines.scripts.append(text_script("둘째 답입니다."))
    recognizer.results.append(Transcript(text="말해 줘"))
    recognizer.results.append(Transcript(text="다시 말해 줘"))
    await _new_conversation(client)

    # 1) 두 번 해도 음성을 만들지 못하면 화면에 알립니다(VR-18).
    synthesizer.failures_left = 2
    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, _pieces, end = await _receive_speech(agent)
    assert end["has_failed"] is True
    await _finished(agent, speech_id, SpeechEndReason.COMPLETED)
    await app.state.voice_turn_service.drain()
    assert output_views == [SpeechOutputStatus(is_failing=True)]

    # 2) 다음 답의 음성을 만들면 알림을 거둡니다.
    await _say(agent, "u2")
    await _accepted(agent, "u2")
    assert len(await _play_to_the_end(agent)) == 1
    await app.state.voice_turn_service.drain()
    assert output_views == [
        SpeechOutputStatus(is_failing=True),
        SpeechOutputStatus(is_failing=False),
    ]


async def test_one_failed_attempt_is_not_told_to_the_screen(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
    output_views: list[SpeechOutputStatus],
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("네, 알겠습니다."))
    recognizer.results.append(Transcript(text="부탁해"))
    synthesizer.failures_left = 1
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)

    # 다시 해서 만든 답은 소리로 나갔으므로 알리지 않습니다.
    assert output_views == []


async def test_problems_are_spoken_instead_of_silence(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    conversation_id = await _new_conversation(client)

    # 1) 말을 글로 바꾸지 못했을 때
    recognizer.results.append(SpeechEngineError("시험용 실패"))
    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)

    # 2) 대화 모델이 정해지지 않았을 때(자리가 비어 있음)
    await clear_slot(db_engine)
    recognizer.results.append(Transcript(text="안녕"))
    await _say(agent, "u2")
    await _accepted(agent, "u2")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 오류의 속 내용 대신 정해 둔 안내를 말하고(VR-11), 대화에는 남기지 않습니다.
    assert synthesizer.texts == [NOTICE_NOT_HEARD, notice_for_error("slot_empty")]
    assert await _messages(client, conversation_id) == []


async def test_after_two_failed_reasks_the_screen_is_suggested(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await _new_conversation(client)
    await clear_slot(db_engine)

    async def _hear(utterance_id: str, result: Transcript | SpeechEngineError) -> None:
        recognizer.results.append(result)
        await _say(agent, utterance_id)
        await _accepted(agent, utterance_id)
        await _play_to_the_end(agent)
        await app.state.voice_turn_service.drain()

    # 세 번 잇달아 알아듣지 못하면, 두 번 다시 물은 뒤에는 화면에 글로 적어 달라고 합니다(VR-09).
    for number in range(3):
        await _hear(f"u{number}", SpeechEngineError("시험용 실패"))
    # 한 번 알아들으면 처음부터 다시 셉니다.
    await _hear("u3", Transcript(text="안녕"))
    await _hear("u4", SpeechEngineError("시험용 실패"))

    assert synthesizer.texts == [
        NOTICE_NOT_HEARD,
        NOTICE_NOT_HEARD,
        NOTICE_NOT_HEARD_USE_SCREEN,
        notice_for_error("slot_empty"),
        NOTICE_NOT_HEARD,
    ]


async def test_answer_with_nothing_to_read_is_announced(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    code_answer = "```python\nprint('안녕')\n```"
    engines.scripts.append(text_script(code_answer))
    recognizer.results.append(Transcript(text="코드 보여 줘"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 코드는 읽지 않고, 화면에 적었다고 말합니다(VR-05). 답은 그대로 기록합니다.
    assert synthesizer.texts == [NOTICE_ON_SCREEN]
    assert await _messages(client, conversation_id) == [
        ("user", "코드 보여 줘", "voice", False),
        ("assistant", code_answer, "model", False),
    ]


async def test_sensitive_values_are_shown_but_never_read_aloud(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    answer = "메모에 적혀 있어요. 와이파이 비밀번호는 hunter2!입니다. 인증번호는 482913입니다. 더 찾을까요?"
    engines.scripts.append(text_script(answer))
    recognizer.results.append(Transcript(text="와이파이 비밀번호 읽어 줘"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 값이 든 문장은 읽지 않고 읽지 않는 까닭을 한 번만 말합니다(VR-15). 다른 문장은 그대로 읽습니다.
    assert synthesizer.texts == ["메모에 적혀 있어요.", NOTICE_SENSITIVE_HIDDEN, "더 찾을까요?"]
    assert not any("hunter2" in text or "482913" in text for text in synthesizer.texts)
    # 화면에는 답이 그대로 보입니다.
    assert await _messages(client, conversation_id) == [
        ("user", "와이파이 비밀번호 읽어 줘", "voice", False),
        ("assistant", answer, "model", False),
    ]


async def test_minimal_mode_is_told_with_a_prepared_voice(
    app: FastAPI,
    agent: FakeAgentLink,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    # 안내 음성을 미리 만들어 둔 뒤, 최소 모드가 되어 음성 인식 서버와 음성 합성 서버가 내려갑니다.
    notices: NoticeVoiceService = app.state.notice_voice_service
    assert await notices.prepare() is True
    synthesizer.texts.clear()
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).set(OPERATING_MODE_SETTING_KEY, "minimal")
    recognizer.results.append(SpeechEngineError("음성 인식 서버가 답하지 않습니다"))
    synthesizer.failures_left = 99

    try:
        await _say(agent, "u1")
        await _accepted(agent, "u1")
        pieces = await _play_to_the_end(agent)
        await app.state.voice_turn_service.drain()
    finally:
        async with session_scope(create_session_factory(db_engine)) as session:
            await session.execute(
                delete(SettingRow).where(SettingRow.key == OPERATING_MODE_SETTING_KEY)
            )

    # 못 들은 까닭을 모드로 말하고, 합성이 안 되어도 미리 만든 소리가 나갑니다(VR-02).
    assert set(synthesizer.texts) == {NOTICE_MINIMAL_MODE}
    audio = b"".join(piece.audio for piece in pieces)
    assert len(audio) == len(NOTICE_MINIMAL_MODE) * BYTES_PER_CHARACTER
    assert app.state.speech_service.output == SpeechOutputStatus(is_failing=False)


async def test_failed_turn_is_announced(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    # 턴 실행기가 한 번 다시 부르므로, 두 번 모두 접속하지 못하게 합니다.
    engines.scripts.extend([EngineUnavailableError("시험용 실패")] * 2)
    recognizer.results.append(Transcript(text="안녕"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    assert synthesizer.texts == [NOTICE_NO_ANSWER]


async def test_disconnected_agent_ends_the_speech(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다."))
    recognizer.results.append(Transcript(text="말해 줘"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, _pieces, _end = await _receive_speech(agent)
    await _started(agent, speech_id, 0)

    # 재생하던 호스트 에이전트가 사라지면 거기까지만 말한 것으로 기록합니다.
    agent.disconnect()
    await app.state.voice_turn_service.drain()
    assert _state(app) is VoiceState.UNAVAILABLE
    assert await _messages(client, conversation_id) == [
        ("user", "말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. ", "model", True),
    ]


async def test_speech_ends_when_playback_is_never_reported(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("네."))
    recognizer.results.append(Transcript(text="안녕"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _receive_speech(agent)

    # 재생 진행을 알리지 않아도, 보낸 길이와 여유 시간이 지나면 턴이 끝납니다.
    await asyncio.wait_for(app.state.voice_turn_service.drain(), timeout=5)
    assert await _messages(client, conversation_id) == [("user", "안녕", "voice", False)]


@pytest.mark.parametrize("summary_enabled", [False])
async def test_long_sentence_is_split_into_several_messages(
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    # 음성이 메시지 하나의 한도를 넘는 긴 문장.
    sentence = "가" * (2 * AUDIO_CHUNK_MAX_BYTES // BYTES_PER_CHARACTER + 10) + "."
    engines.scripts.append(text_script(sentence))
    recognizer.results.append(Transcript(text="길게"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    pieces = await _play_to_the_end(agent)

    assert [(piece.segment, piece.is_segment_end) for piece in pieces] == [
        (0, False),
        (0, False),
        (0, True),
    ]
    assert sum(len(piece.audio) for piece in pieces) == len(sentence) * BYTES_PER_CHARACTER
    assert all(len(piece.audio) <= AUDIO_CHUNK_MAX_BYTES for piece in pieces)


async def test_utterance_longer_than_the_limit_is_cut(
    app: FastAPI, agent: FakeAgentLink, client: httpx.AsyncClient, recognizer: FakeRecognizer
) -> None:
    recognizer.results.append(Transcript(text=""))
    await _new_conversation(client)

    # 한도는 1초입니다. 0.1초 조각 열두 개를 보내면 열 개까지만 듣습니다.
    await _say(agent, "u1", chunks=12)
    assert (await agent.expect(KIND_UTTERANCE_RESULT))["outcome"] == "ignored"
    await app.state.voice_turn_service.drain()

    heard_audio, _sample_rate = recognizer.heard[0]
    assert len(heard_audio) == len(_MIC_CHUNK) * 10


async def test_cancelled_utterance_is_dropped(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    recognizer: FakeRecognizer,
) -> None:
    await _new_conversation(client)
    await _listening(agent, ListeningState.LISTENING)

    # 호출된 뒤 아무 말도 없어 호스트 에이전트가 말을 거둡니다.
    await agent.send(
        KIND_UTTERANCE_START, UtteranceStart(utterance_id="u1", sample_rate=_MIC_SAMPLE_RATE)
    )
    await agent.send(KIND_UTTERANCE_CANCEL, UtteranceCancel(utterance_id="u1"))
    await agent.sync()
    await app.state.voice_turn_service.drain()

    assert agent.pending_kinds() == []
    assert recognizer.heard == []
    assert _state(app) is VoiceState.LISTENING


async def test_typed_and_spoken_turns_share_one_conversation(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.extend([text_script("네, 적어 둘게요."), text_script("우유라고 하셨어요.")])
    conversation_id = await _new_conversation(client)

    # 글로 먼저 묻고, 같은 대화를 말로 이어 갑니다(VO-10).
    typed = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "우유 사야 해"}
    )
    assert typed.status_code == 200
    recognizer.results.append(Transcript(text="내가 뭐 사야 한다고 했지?"))
    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    assert await _messages(client, conversation_id) == [
        ("user", "우유 사야 해", "screen", False),
        ("assistant", "네, 적어 둘게요.", "model", False),
        ("user", "내가 뭐 사야 한다고 했지?", "voice", False),
        ("assistant", "우유라고 하셨어요.", "model", False),
    ]
    # 말로 한 턴의 모델 입력에 앞선 글 대화가 들어 있습니다.
    spoken_request = engines.engines[0].requests[1]
    assert any("우유 사야 해" in message.text for message in spoken_request.messages)


@pytest.mark.parametrize("summary_enabled", [False])
async def test_regenerated_answer_drops_sentences_not_yet_spoken(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    # 첫 답에 다른 나라 글자가 섞여, 모델이 답을 처음부터 다시 만듭니다.
    engines.scripts.extend(
        [
            text_script("하나입니다. ", "둘입니다. ", "그것은 重要한 문제입니다. ", "끝"),
            text_script("네, 다시 말할게요."),
        ]
    )
    recognizer.results.append(Transcript(text="말해 줘"))
    conversation_id = await _new_conversation(client)

    # 음성 합성이 느려, 첫 문장의 음성을 만드는 사이에 둘째 문장이 차례를 기다립니다.
    hold = AnswerHold(after_chunks=2)
    engines.holds.append(hold)
    synthesizer.gate.clear()
    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await hold.reached.wait()
    while synthesizer.texts != ["하나입니다."]:
        await asyncio.sleep(0.01)

    # 모델이 답을 다시 만들기 시작한 뒤에야 음성 합성이 풀립니다.
    hold.release.set()
    while len(engines.engines[0].requests) < 2:
        await asyncio.sleep(0.01)
    synthesizer.gate.set()
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 이미 만들던 첫 문장은 말하지만, 차례를 기다리던 둘째 문장은 버립니다.
    assert synthesizer.texts == ["하나입니다.", "네, 다시 말할게요."]
    assert (await _messages(client, conversation_id))[-1] == (
        "assistant",
        "네, 다시 말할게요.",
        "model",
        False,
    )


async def test_first_spoken_turn_starts_a_conversation(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("안녕하세요."))
    recognizer.results.append(Transcript(text="안녕, 프라이데이"))
    # 대화가 하나도 없는 처음 상태를 만듭니다. 다른 테스트가 남긴 대화가 한 쪽을 넘을 수 있어 빌 때까지 지웁니다.
    while existing := (await client.get("/conversations", params={"limit": 100})).json()["items"]:
        for conversation in existing:
            await client.delete(f"/conversations/{conversation['id']}")
    assert (await client.get("/conversations")).json()["items"] == []

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    conversations = (await client.get("/conversations")).json()["items"]
    assert [conversation["title"] for conversation in conversations] == ["안녕, 프라이데이"]
    assert await _messages(client, conversations[0]["id"]) == [
        ("user", "안녕, 프라이데이", "voice", False),
        ("assistant", "안녕하세요.", "model", False),
    ]


# ── 눈으로 봐야 할 내용(UI-12) ───────────────────────────


def _screen_mode(app: FastAPI) -> ScreenMode:
    """지금의 화면 모드. 함수로 읽어, 타입 검사기가 앞선 확인의 값으로 좁혀 보지 않게 합니다."""
    display: DisplayService = app.state.display_service
    return display.status.mode


@pytest.fixture
async def minimized(app: FastAPI, db_engine: AsyncEngine) -> AsyncIterator[DisplayService]:
    """최소화·음성 모드로 둔 화면 표시 서비스. 고른 값이 다른 시험으로 새지 않게 끝나면 지웁니다."""
    display: DisplayService = app.state.display_service
    await display.set_mode(ScreenMode.MINIMIZED)
    yield display
    async with session_scope(create_session_factory(db_engine)) as session:
        await SettingsRepository(session).delete(VISUAL_CONTENT_KEY)


@pytest.mark.parametrize(
    ("answer", "spoken"),
    [
        # 말한 뒤에 읽지 않은 코드가 남았습니다.
        (
            "함수는 이렇게 씁니다.\n\n```python\nprint('안녕')\n```",
            ["함수는 이렇게 씁니다.", NOTICE_MORE_ON_SCREEN],
        ),
        # 읽을 것이 하나도 없습니다.
        ("```python\nprint('안녕')\n```", [NOTICE_ON_SCREEN]),
        # 민감한 값을 읽지 않았습니다. 그 안내가 화면을 보라고 말하므로 덧붙이지 않습니다.
        ("와이파이 비밀번호는 hunter2!입니다.", [NOTICE_SENSITIVE_HIDDEN]),
    ],
)
async def test_content_that_is_not_read_aloud_opens_the_screen(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
    minimized: DisplayService,
    answer: str,
    spoken: list[str],
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(answer))
    recognizer.results.append(Transcript(text="보여 줘"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 화면에 적어 두었다고 말하고(VR-05), 최대화 모드로 바꿔 보여 줍니다(UI-12).
    assert synthesizer.texts == spoken
    assert _screen_mode(app) is ScreenMode.MAXIMIZED


async def test_an_answer_read_in_full_keeps_the_screen_minimized(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
    minimized: DisplayService,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("지금은 오후 세 시입니다."))
    recognizer.results.append(Transcript(text="몇 시야"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    assert synthesizer.texts == ["지금은 오후 세 시입니다."]
    assert _screen_mode(app) is ScreenMode.MINIMIZED


async def test_the_mode_is_kept_and_only_told_when_that_is_chosen(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
    minimized: DisplayService,
) -> None:
    await assign_model(db_engine)
    await minimized.set_visual_content(VisualContentAction.ANNOUNCE)
    engines.scripts.append(text_script("주소는 이렇습니다. https://example.com/a"))
    recognizer.results.append(Transcript(text="주소 알려 줘"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 모드는 그대로 두고 말로만 알립니다.
    assert synthesizer.texts == ["주소는 이렇습니다.", NOTICE_MORE_ON_SCREEN]
    assert _screen_mode(app) is ScreenMode.MINIMIZED


# ── 긴 답은 줄여서 말하기 ─────────────────────────────────────

# 소리 내어 읽으면 빈칸 빼고 102자인 답. 기준(100자)을 넘어 줄여서 말합니다.
_LONG_ANSWER = (
    "설치는 세 단계로 이루어져 있고 모두 합쳐 십 분쯤 걸립니다. ",
    "먼저 공식 사이트에서 설치 파일을 내려받아 바탕 화면에 둡니다. ",
    "그다음 파일을 실행해 안내에 따라 설치할 폴더를 고릅니다. ",
    "마지막으로 PC를 다시 시작하면 설정이 모두 적용됩니다.",
)
_SUMMARY = ("설치는 세 단계이고 십 분쯤 걸립니다.", "파일을 받아 실행한 뒤 다시 시작하면 됩니다.")


async def test_speech_waits_until_the_written_answer_is_complete(
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다."))
    hold = AnswerHold(after_chunks=2)
    engines.holds.append(hold)
    recognizer.results.append(Transcript(text="말해 줘"))
    await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await hold.reached.wait()
    await agent.sync()

    # 답이 얼마나 길지 모르므로, 글 대답이 다 써질 때까지는 말하지 않습니다.
    assert agent.pending_kinds() == []
    assert synthesizer.texts == []

    # 다 써진 답이 기준 길이 안이면 줄이지 않고 그대로 말합니다.
    hold.release.set()
    pieces = await _play_to_the_end(agent)
    assert sorted({piece.segment for piece in pieces}) == [0, 1, 2]
    assert synthesizer.texts == ["첫 문장입니다.", "둘째 문장입니다.", "셋째 문장입니다."]
    assert engines.summary_requests == []


async def test_long_answer_is_summarized_before_it_is_spoken(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    turn_views: list[VoiceTurnView],
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_LONG_ANSWER))
    engines.summary_scripts.append(text_script(" ".join(_SUMMARY)))
    recognizer.results.append(Transcript(text="어떻게 설치해?"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 모델이 한 번 더 줄인 말만 들려주고, 나머지는 화면에 있다고 알립니다.
    assert synthesizer.texts == [*_SUMMARY, NOTICE_MORE_ON_SCREEN]
    summary_request = engines.summary_requests[0].messages[1].plain_text
    assert "어떻게 설치해?" in summary_request
    assert "".join(_LONG_ANSWER) in summary_request

    # 화면과 대화 기록에는 글 대답 전체가 그대로 남습니다.
    assert turn_views[-1].answer_text == "".join(_LONG_ANSWER)
    assert await _messages(client, conversation_id) == [
        ("user", "어떻게 설치해?", "voice", False),
        ("assistant", "".join(_LONG_ANSWER), "model", False),
    ]


async def test_leading_sentences_are_spoken_when_the_answer_cannot_be_summarized(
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
    # 줄인 말의 대본이 없어, 줄이는 요청이 실패합니다.
    recognizer.results.append(Transcript(text="어떻게 설치해?"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 기준 길이 안에 드는 앞의 세 문장만 말하고, 나머지는 화면에 있다고 알립니다.
    spoken = [sentence.strip() for sentence in _LONG_ANSWER[:3]]
    assert synthesizer.texts == [*spoken, NOTICE_MORE_ON_SCREEN]
    assert (await _messages(client, conversation_id))[-1] == (
        "assistant",
        "".join(_LONG_ANSWER),
        "model",
        False,
    )


async def test_barge_in_during_the_summary_keeps_the_written_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(*_LONG_ANSWER))
    engines.summary_scripts.append(text_script(" ".join(_SUMMARY)))
    recognizer.results.append(Transcript(text="어떻게 설치해?"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    speech_id, _pieces, _end = await _receive_speech(agent)

    # 줄인 말의 첫 문장을 듣다가 끼어듭니다.
    await _started(agent, speech_id, 0)
    await _finished(agent, speech_id, SpeechEndReason.BARGE_IN)
    await app.state.voice_turn_service.drain()

    # 글 대답 전체는 화면에 있으므로, 기록을 들은 데까지로 줄이지 않습니다.
    assert await _messages(client, conversation_id) == [
        ("user", "어떻게 설치해?", "voice", False),
        ("assistant", "".join(_LONG_ANSWER), "model", False),
    ]


async def test_new_utterance_while_summarizing_does_not_wait_for_the_summary(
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
    # 줄이는 요청이 끝나지 않고 멈춰 있습니다.
    summarizing = AnswerHold(after_chunks=0)
    engines.summary_holds.append(summarizing)
    recognizer.results.extend([Transcript(text="어떻게 설치해?"), Transcript(text="그만")])
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await summarizing.reached.wait()

    # 줄이는 사이에 멈추라고 말합니다. 줄인 말을 기다리지 않고 바로 따릅니다.
    await _say(agent, "u2")
    await agent.expect(KIND_SPEECH_STOP)
    await _accepted(agent, "u2")
    await _play_to_the_end(agent)
    await app.state.voice_turn_service.drain()

    # 들려준 것이 없으므로 답은 기록에 남지 않습니다(VR-19).
    assert synthesizer.texts == [NOTICE_STOPPED]
    assert await _messages(client, conversation_id) == [
        ("user", "어떻게 설치해?", "voice", False),
    ]


async def test_barge_in_while_the_answer_is_held_records_no_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다."))
    hold = AnswerHold(after_chunks=2)
    engines.holds.append(hold)
    recognizer.results.extend([Transcript(text="말해 줘"), Transcript(text="")])
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _accepted(agent, "u1")
    await hold.reached.wait()

    # 글 대답을 쓰는 중에 새 말이 시작됩니다. 아직 소리 낸 문장이 없습니다.
    await _say(agent, "u2")
    await agent.expect(KIND_SPEECH_STOP)
    assert (await agent.expect(KIND_UTTERANCE_RESULT))["outcome"] == "ignored"
    await app.state.voice_turn_service.drain()

    assert synthesizer.texts == []
    assert await _messages(client, conversation_id) == [("user", "말해 줘", "voice", False)]
