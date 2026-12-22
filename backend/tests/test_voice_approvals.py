"""
@file test_voice_approvals.py
@description 도구를 쓰는 음성 턴을 확인합니다 — 먼저 말하고 수행하기(VR-21), 말로 묻고 음성 대답으로 승인받기(VR-08).
@module backend.tests.test_voice_approvals

테스트가 호스트 에이전트 노릇을 합니다. 실제 PostgreSQL, 대본대로 답하는 엔진, 시험용 음성 인식·합성을 씁니다.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.speech_engines import SpeechEngineError, Transcript
from backend.app.services.voice_phrases import (
    NOTICE_ANSWER_UNCLEAR,
    NOTICE_ANSWER_UNCLEAR_STRICT,
    NOTICE_PROCEEDING,
    NOTICE_STOPPED,
    NOTICE_WILL_CHECK,
    NOTICE_WILL_DO,
)
from backend.app.services.voice_session_service import VoiceSessionService
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.tool_fakes import FakeTool, tool_call_script
from backend.tests.voice_fakes import FakeAgentLink, FakeRecognizer, FakeSynthesizer
from backend.tests.web_fakes import SEARCH_URL_PREFIX, FakeWebBrowser, result_page
from harness.engines.scripted import text_script
from shared.config.settings import ToolGatewaySettings, VoiceSettings
from shared.domain.tools import PermissionGrade
from shared.domain.voice import SpeechEndReason, VoiceState
from shared.protocol.host_link import (
    KIND_SPEECH_AUDIO,
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_SPEECH_SEGMENT_STARTED,
    KIND_SPEECH_STOP,
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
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
_REASK_LIMIT = 1
_WAIT_SECONDS = 5.0
# 승인을 묻는 말(시험용 도구의 이름, 대상, 영향으로 만든 것).
_QUESTION_2 = "확인이 필요한 동작입니다. close 하기. 대상은 메모장. 시험용 영향 진행하시겠습니까?"
_QUESTION_3 = (
    "확인이 필요한 동작입니다. erase 하기. 대상은 휴지통. 시험용 영향 "
    "되돌릴 수 없는 동작입니다. 진행하시겠습니까?"
)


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
def tools(request: pytest.FixtureRequest) -> ToolGatewaySettings:
    """도구 게이트웨이의 한도. 테스트가 `indirect`로 값을 넘기면 그 값으로 바꿉니다."""
    overrides: dict[str, Any] = getattr(request, "param", {})
    return ToolGatewaySettings(**overrides, _env_file=None)


@pytest.fixture
def browser() -> FakeWebBrowser:
    return FakeWebBrowser()


@pytest.fixture
def app(
    db_engine: AsyncEngine,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    tools: ToolGatewaySettings,
    browser: FakeWebBrowser,
) -> FastAPI:
    voice = VoiceSettings(approval_reask_limit=_REASK_LIMIT, _env_file=None)
    return create_app(
        build_test_settings(voice=voice, tools=tools),
        engine=db_engine,
        chat_engines=engines,
        recognizer=recognizer,
        synthesizer=synthesizer,
        browser=browser,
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


def _add_tool(app: FastAPI, name: str, grade: PermissionGrade) -> FakeTool:
    """시험용 도구를 등록부에 넣습니다."""
    tool = FakeTool(name, grade)
    app.state.tool_registry.register(tool)
    return tool


def _state(app: FastAPI) -> VoiceState:
    voice: VoiceSessionService = app.state.voice_session_service
    return voice.status.state


async def _new_conversation(client: httpx.AsyncClient) -> str:
    response = await client.post("/conversations")
    assert response.status_code == 201
    return str(response.json()["id"])


async def _messages(client: httpx.AsyncClient, conversation_id: str) -> list[tuple[str, str]]:
    """대화에 기록된 사용자의 말과 프라이데이의 답을 (역할, 글)로 내줍니다."""
    body = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    return [(item["role"], item["text"]) for item in body["items"] if item["role"] != "tool"]


async def _last_activity(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.get("/activities", params={"limit": 1})
    assert response.status_code == 200
    return dict(response.json()["items"][0])


async def _pending_ids(client: httpx.AsyncClient) -> list[str]:
    items = (await client.get("/approvals/pending")).json()["items"]
    return [str(item["id"]) for item in items]


async def _say(agent: FakeAgentLink, utterance_id: str, outcome: str = "accepted") -> None:
    """말 하나를 처음부터 끝까지 넘기고, 백엔드가 어떻게 다뤘는지 확인합니다."""
    start = UtteranceStart(utterance_id=utterance_id, sample_rate=_MIC_SAMPLE_RATE)
    await agent.send(KIND_UTTERANCE_START, start)
    audio = UtteranceAudio(utterance_id=utterance_id, audio=pack_audio(_MIC_CHUNK))
    await agent.send(KIND_UTTERANCE_AUDIO, audio)
    await agent.send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id=utterance_id))
    result = await agent.expect(KIND_UTTERANCE_RESULT)
    assert result == {"utterance_id": utterance_id, "outcome": outcome}


async def _receive_speech(agent: FakeAgentLink) -> tuple[str, dict[str, Any]]:
    """말하기 하나를 `speech.end`까지 받아, 그 식별 값과 끝 메시지를 내줍니다."""
    while True:
        envelope = await agent.receive()
        if envelope.kind == KIND_SPEECH_END:
            return str(envelope.payload["speech_id"]), envelope.payload
        assert envelope.kind == KIND_SPEECH_AUDIO


async def _finish(agent: FakeAgentLink, speech_id: str, reason: SpeechEndReason) -> None:
    started = SpeechSegmentStarted(speech_id=speech_id, segment=0)
    await agent.send(KIND_SPEECH_SEGMENT_STARTED, started)
    await agent.send(KIND_SPEECH_FINISHED, SpeechFinished(speech_id=speech_id, reason=reason))
    await agent.sync()


async def _play(agent: FakeAgentLink) -> dict[str, Any]:
    """말하기 하나를 받아 끝까지 재생한 것으로 알리고, 그 끝 메시지를 내줍니다."""
    speech_id, end = await _receive_speech(agent)
    await _finish(agent, speech_id, SpeechEndReason.COMPLETED)
    return end


async def _drain(app: FastAPI) -> None:
    await app.state.voice_turn_service.drain()


# ── 먼저 말하고 수행하기(VR-21) ───────────────────────────────


async def test_lookup_is_announced_and_runs_only_after_the_announcement_is_played(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "look", PermissionGrade.READ)
    engines.scripts += [tool_call_script("look"), text_script("세 시예요.")]
    recognizer.results.append(Transcript(text="지금 몇 시야?"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    speech_id, _end = await _receive_speech(agent)

    # 먼저 한 말을 다 들려주기 전에는 수행하지 않습니다.
    assert synthesizer.texts == [NOTICE_WILL_CHECK]
    assert tool.calls == []
    await _finish(agent, speech_id, SpeechEndReason.COMPLETED)
    await _play(agent)
    await _drain(app)

    assert len(tool.calls) == 1
    assert synthesizer.texts == [NOTICE_WILL_CHECK, "세 시예요."]
    # 대신 한 짧은 대답은 대화 기록에 남기지 않습니다.
    assert await _messages(client, conversation_id) == [
        ("user", "지금 몇 시야?"),
        ("assistant", "세 시예요."),
    ]


async def test_light_change_gets_a_different_announcement(
    app: FastAPI,
    agent: FakeAgentLink,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "volume", PermissionGrade.LIGHT)
    engines.scripts += [tool_call_script("volume"), text_script("줄였어요.")]
    recognizer.results.append(Transcript(text="소리 줄여 줘"))

    await _say(agent, "u1")
    await _play(agent)
    await _play(agent)
    await _drain(app)

    assert synthesizer.texts == [NOTICE_WILL_DO, "줄였어요."]
    assert len(tool.calls) == 1


async def test_what_the_model_says_first_replaces_the_announcement(
    app: FastAPI,
    agent: FakeAgentLink,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "look", PermissionGrade.READ)
    engines.scripts += [
        tool_call_script("look", say="잠시만요. "),
        tool_call_script("look"),
        text_script("세 시예요."),
    ]
    recognizer.results.append(Transcript(text="지금 몇 시야?"))

    await _say(agent, "u1")
    speech_id, _end = await _receive_speech(agent)
    assert tool.calls == []
    await _finish(agent, speech_id, SpeechEndReason.COMPLETED)
    await _play(agent)
    await _drain(app)

    # 두 번째 도구 호출 앞에서는 이미 말한 뒤라 거듭 말하지 않습니다.
    assert synthesizer.texts == ["잠시만요.", "세 시예요."]
    assert len(tool.calls) == 2


async def test_barge_in_during_the_announcement_cancels_the_action(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "volume", PermissionGrade.LIGHT)
    engines.scripts.append(tool_call_script("volume"))
    recognizer.results.append(Transcript(text="소리 줄여 줘"))

    await _say(agent, "u1")
    speech_id, _end = await _receive_speech(agent)
    await _finish(agent, speech_id, SpeechEndReason.BARGE_IN)
    await _drain(app)

    assert tool.calls == []
    assert (await _last_activity(client))["outcome"] == "cancelled"


# ── 말로 묻고 음성 대답으로 승인받기(VR-08) ───────────────────────


async def test_reversible_action_is_asked_aloud_and_runs_after_a_spoken_yes(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "close", PermissionGrade.REVERSIBLE)
    engines.scripts += [
        tool_call_script("close", '{"target": "메모장"}'),
        text_script("닫았어요."),
    ]
    recognizer.results += [Transcript(text="메모장 닫아 줘"), Transcript(text="네, 닫아 줘")]
    conversation_id = await _new_conversation(client)

    # 대상과 동작을 말로 묻고, 대답을 기다릴 시간만큼 호출어 없이 듣게 합니다.
    await _say(agent, "u1")
    end = await _play(agent)
    assert synthesizer.texts == [_QUESTION_2]
    assert 80 < end["follow_up_seconds"] <= 90
    assert _state(app) is VoiceState.APPROVAL
    assert tool.calls == []
    assert len(await _pending_ids(client)) == 1

    # 승인하는 대답을 듣고, 진행한다고 말한 뒤에 수행합니다.
    await _say(agent, "u2")
    speech_id, end = await _receive_speech(agent)
    assert synthesizer.texts[-1] == NOTICE_PROCEEDING
    assert end["follow_up_seconds"] is None
    assert tool.calls == []
    await _finish(agent, speech_id, SpeechEndReason.COMPLETED)
    await _play(agent)
    await _drain(app)

    assert tool.calls == [{"target": "메모장"}]
    assert synthesizer.texts == [_QUESTION_2, NOTICE_PROCEEDING, "닫았어요."]
    assert await _pending_ids(client) == []
    activity = await _last_activity(client)
    assert (activity["outcome"], activity["approval_status"], activity["approval_channel"]) == (
        "succeeded",
        "approved",
        "voice",
    )
    # 묻는 말과 대답은 대화 기록에 남기지 않습니다.
    assert await _messages(client, conversation_id) == [
        ("user", "메모장 닫아 줘"),
        ("assistant", "닫았어요."),
    ]


async def test_spoken_no_while_the_question_is_playing_denies_the_action(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "close", PermissionGrade.REVERSIBLE)
    engines.scripts += [
        tool_call_script("close", '{"target": "메모장"}'),
    ]
    recognizer.results += [Transcript(text="메모장 닫아 줘"), Transcript(text="아니, 하지 마")]

    # 묻는 말을 끝까지 듣지 않고 대답해도 턴은 멈추지 않습니다.
    await _say(agent, "u1")
    speech_id, _end = await _receive_speech(agent)
    await _finish(agent, speech_id, SpeechEndReason.BARGE_IN)
    await _say(agent, "u2")
    await _play(agent)
    await _drain(app)

    assert tool.calls == []
    # 거부하면 모델에 다시 맡기지 않고 정해 둔 말로 턴을 끝냅니다(다시 묻거나 다시 부르지 않게).
    assert synthesizer.texts == [_QUESTION_2, "거부하셔서 하지 않았습니다."]
    activity = await _last_activity(client)
    assert (activity["outcome"], activity["approval_status"], activity["approval_channel"]) == (
        "denied",
        "denied",
        "voice",
    )


async def test_unclear_answer_is_asked_again_only_a_few_times(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "close", PermissionGrade.REVERSIBLE)
    engines.scripts += [
        tool_call_script("close", '{"target": "메모장"}'),
        text_script("닫았어요."),
    ]
    recognizer.results += [
        Transcript(text="메모장 닫아 줘"),
        Transcript(text="오늘 날씨 어때?"),
        SpeechEngineError("시험용 실패"),
        Transcript(text=""),
        Transcript(text="응"),
    ]

    await _say(agent, "u1")
    await _play(agent)

    # 알 수 없는 대답에는 다시 묻고, 남은 시간만큼 다시 듣게 합니다.
    await _say(agent, "u2")
    end = await _play(agent)
    assert synthesizer.texts == [_QUESTION_2, NOTICE_ANSWER_UNCLEAR]
    assert 80 < end["follow_up_seconds"] <= 90

    # 정한 횟수를 넘으면 말없이 기다립니다. 잡음은 대답으로 세지 않습니다.
    await _say(agent, "u3")
    await _say(agent, "u4", "ignored")
    await agent.sync()
    assert agent.pending_kinds() == []
    assert tool.calls == []
    assert len(await _pending_ids(client)) == 1

    await _say(agent, "u5")
    await _play(agent)
    await _play(agent)
    await _drain(app)
    assert len(tool.calls) == 1
    assert synthesizer.texts[2:] == [NOTICE_PROCEEDING, "닫았어요."]


async def test_irreversible_action_needs_a_plain_and_confident_yes(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "erase", PermissionGrade.IRREVERSIBLE)
    engines.scripts += [
        tool_call_script("erase", '{"target": "휴지통"}'),
        text_script("비웠어요."),
    ]
    recognizer.results += [
        Transcript(text="휴지통 비워 줘"),
        # 2등급이라면 승인으로 볼 말입니다.
        Transcript(text="응 비워", confidence=0.9),
        # 승인의 말이지만 잘못 들었을 수 있습니다.
        Transcript(text="네", confidence=0.2),
        Transcript(text="네", confidence=0.9),
    ]

    # 되돌릴 수 없음을 함께 말합니다.
    await _say(agent, "u1")
    await _play(agent)
    assert synthesizer.texts == [_QUESTION_3]

    await _say(agent, "u2")
    await _play(agent)
    assert synthesizer.texts[-1] == NOTICE_ANSWER_UNCLEAR_STRICT
    await _say(agent, "u3")
    await agent.sync()
    assert tool.calls == []
    assert len(await _pending_ids(client)) == 1

    await _say(agent, "u4")
    await _play(agent)
    await _play(agent)
    await _drain(app)
    assert tool.calls == [{"target": "휴지통"}]
    assert (await _last_activity(client))["grade"] == 3


async def test_stop_command_instead_of_an_answer_stops_the_turn_without_acting(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "close", PermissionGrade.REVERSIBLE)
    engines.scripts.append(tool_call_script("close", '{"target": "메모장"}'))
    recognizer.results += [Transcript(text="메모장 닫아 줘"), Transcript(text="프라이데이, 그만")]

    await _say(agent, "u1")
    await _play(agent)
    await _say(agent, "u2")
    await _play(agent)
    await _drain(app)

    assert tool.calls == []
    # 멈췄다고 답하면서, 물어 놓은 동작은 하지 않았다고 알립니다(AG-03).
    assert synthesizer.texts == [_QUESTION_2, f"{NOTICE_STOPPED} close 하기는 하지 않았습니다."]
    assert await _pending_ids(client) == []
    activity = await _last_activity(client)
    assert (activity["outcome"], activity["approval_status"]) == ("cancelled", "cancelled")


async def test_searched_answer_ends_with_the_names_of_its_sources(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    browser: FakeWebBrowser,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    search_url = f"{SEARCH_URL_PREFIX}%EC%84%9C%EC%9A%B8+%EB%82%A0%EC%94%A8"
    browser.pages[search_url] = result_page(
        search_url,
        ("서울 날씨 - 예시 기상청", "https://www.weather.example.org/seoul", "맑음"),
        ("내일 한파 | 예시뉴스", "https://news.example.net/a/1", "영하 9도"),
    )
    engines.scripts += [
        tool_call_script("web_search", '{"query": "서울 날씨"}'),
        text_script("오늘 서울은 맑아요."),
    ]
    recognizer.results.append(Transcript(text="오늘 서울 날씨 어때?"))
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _play(agent)
    await _play(agent)
    await _drain(app)

    # 음성으로는 출처의 이름만 말하고 주소는 말하지 않습니다(WB-01).
    assert synthesizer.texts == [
        NOTICE_WILL_CHECK,
        "오늘 서울은 맑아요.",
        "출처는 예시 기상청, 예시뉴스입니다.",
    ]
    # 출처를 알린 말은 대화 기록에 남기지 않고, 주소는 답에 붙여 화면에 보입니다.
    body = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert [(item["role"], item["text"]) for item in body["items"]] == [
        ("user", "오늘 서울 날씨 어때?"),
        ("assistant", "오늘 서울은 맑아요."),
    ]
    assert [source["url"] for source in body["items"][-1]["sources"]] == [
        "https://www.weather.example.org/seoul",
        "https://news.example.net/a/1",
    ]


@pytest.mark.parametrize(
    "tools", [{"progress_notice_seconds": 0.05, "progress_repeat_seconds": 600.0}], indirect=True
)
async def test_long_action_is_shown_on_the_screen_and_announced_once_it_takes_long(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    hold = asyncio.Event()
    slow = FakeTool("slow", PermissionGrade.LIGHT, hold=hold)
    app.state.tool_registry.register(slow)
    engines.scripts += [tool_call_script("slow"), text_script("옮겼어요.")]
    recognizer.results.append(Transcript(text="옮겨 줘"))
    conversation_id = await _new_conversation(client)
    notice = "slow 하기, 아직 하는 중입니다. 조금만 기다려 주십시오."

    await _say(agent, "u1")
    await _play(agent)
    async with asyncio.timeout(_WAIT_SECONDS):
        await slow.started.wait()

    # 수행하는 동안 화면에는 무엇을 언제부터 하는지 알립니다(AG-02).
    status = (await client.get("/voice-status")).json()["voice"]
    assert (status["state"], status["work"]["title"]) == ("working", "slow 하기")
    assert status["work"]["started_at"] is not None
    # 수행이 길어지면 아직 하는 중이라고 말합니다.
    async with asyncio.timeout(_WAIT_SECONDS):
        while notice not in synthesizer.texts:
            await asyncio.sleep(0.01)

    hold.set()
    await _play(agent)
    await _drain(app)

    assert synthesizer.texts == [NOTICE_WILL_DO, notice, "옮겼어요."]
    assert (await client.get("/voice-status")).json()["voice"]["work"] is None
    # 진행을 알린 말은 대화 기록에 남기지 않습니다.
    assert await _messages(client, conversation_id) == [
        ("user", "옮겨 줘"),
        ("assistant", "옮겼어요."),
    ]


async def test_stop_command_reports_how_far_the_turn_got(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    _add_tool(app, "look", PermissionGrade.READ)
    slow = FakeTool("slow", PermissionGrade.LIGHT, hold=asyncio.Event())
    app.state.tool_registry.register(slow)
    engines.scripts += [tool_call_script("look"), tool_call_script("slow")]
    recognizer.results += [Transcript(text="찾아서 옮겨 줘"), Transcript(text="그만")]
    conversation_id = await _new_conversation(client)

    # 첫 도구는 끝나고, 둘째 도구가 도는 중에 멈추라고 말합니다.
    await _say(agent, "u1")
    await _play(agent)
    async with asyncio.timeout(_WAIT_SECONDS):
        await slow.started.wait()
    await agent.send(
        KIND_UTTERANCE_START, UtteranceStart(utterance_id="u2", sample_rate=_MIC_SAMPLE_RATE)
    )
    # 말이 시작되자마자 하던 턴을 멈춥니다. 다음 문장을 받으려고 열어 둔 말하기도 거둡니다.
    await agent.expect(KIND_SPEECH_STOP)
    await agent.send(KIND_UTTERANCE_END, UtteranceEnd(utterance_id="u2"))
    assert await agent.expect(KIND_UTTERANCE_RESULT) == {
        "utterance_id": "u2",
        "outcome": "accepted",
    }
    await _play(agent)
    await _drain(app)

    assert synthesizer.texts == [
        NOTICE_WILL_CHECK,
        f"{NOTICE_STOPPED} look 하기는 이미 마쳤습니다. "
        "slow 하기는 하던 중에 멈춰서, 끝났는지 확인이 필요합니다.",
    ]
    assert await _messages(client, conversation_id) == [("user", "찾아서 옮겨 줘"), ("notice", "")]
    assert (await _last_activity(client))["outcome"] == "cancelled"


async def test_answer_on_screen_stops_the_question_that_is_still_playing(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "close", PermissionGrade.REVERSIBLE)
    engines.scripts += [
        tool_call_script("close", '{"target": "메모장"}'),
    ]
    recognizer.results.append(Transcript(text="메모장 닫아 줘"))

    await _say(agent, "u1")
    question_id, _end = await _receive_speech(agent)
    (approval_id,) = await _pending_ids(client)
    response = await client.post(f"/approvals/{approval_id}/decision", json={"decision": "deny"})
    assert response.status_code == 200

    # 묻던 말을 멈추고, 턴은 이어서 답합니다.
    assert await agent.expect(KIND_SPEECH_STOP) == {"speech_id": question_id}
    await _play(agent)
    await _drain(app)
    assert tool.calls == []
    # 거부하면 모델에 다시 맡기지 않고 정해 둔 말로 턴을 끝냅니다(다시 묻거나 다시 부르지 않게).
    assert synthesizer.texts == [_QUESTION_2, "거부하셔서 하지 않았습니다."]
    assert (await _last_activity(client))["approval_channel"] == "screen"


async def test_new_command_after_the_answer_is_not_taken_as_another_answer(
    app: FastAPI,
    agent: FakeAgentLink,
    client: httpx.AsyncClient,
    engines: ScriptedEngines,
    recognizer: FakeRecognizer,
    synthesizer: FakeSynthesizer,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    tool = _add_tool(app, "close", PermissionGrade.REVERSIBLE)
    engines.scripts += [
        tool_call_script("close", '{"target": "메모장"}'),
        text_script("네, 말씀하세요."),
    ]
    recognizer.results += [
        Transcript(text="메모장 닫아 줘"),
        Transcript(text="아니요"),
        Transcript(text="네"),
    ]
    conversation_id = await _new_conversation(client)

    await _say(agent, "u1")
    await _play(agent)
    await _say(agent, "u2")
    await _play(agent)
    await _drain(app)

    # 승인을 기다리지 않을 때의 "네"는 보통의 말입니다.
    await _say(agent, "u3")
    await _play(agent)
    await _drain(app)
    assert tool.calls == []
    assert synthesizer.texts[-1] == "네, 말씀하세요."
    assert (await _messages(client, conversation_id))[-2:] == [
        ("user", "네"),
        ("assistant", "네, 말씀하세요."),
    ]
