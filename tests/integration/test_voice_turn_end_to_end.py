"""
@file test_voice_turn_end_to_end.py
@description 호스트 에이전트의 음성 대화와 백엔드의 음성 턴을 실제 코드끼리 이어, 말 한마디가 답의 소리로 돌아오기까지를 확인합니다.
@module tests.integration.test_voice_turn_end_to_end

양쪽 모두 실제 코드입니다. 호스트 에이전트는 연결(HST-LINK), 듣기 상태(HST-WAKE), 재생 대기열(HST-AUD)을,
백엔드는 연결 관리, 음성 턴, 말하기, 대화 서비스와 실제 PostgreSQL을 씁니다. 가짜인 것은 소리 장치,
호출어·말소리 감지기, 음성 인식·합성 서버, 모델 엔진이고, 둘 사이의 WebSocket은 메모리의 줄로 대신합니다.
"""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from agent.link.backend_link import BackendLink
from agent.link.ports import LinkChannel, LinkClosedError
from agent.tests.voice_fakes import (
    FRAME_SECONDS,
    SAMPLE_RATE,
    SILENCE_FRAME,
    WAKE_FRAME,
    FakeMicrophone,
    FakeSpeaker,
    FakeSpeechDetector,
    FakeWakeWord,
    speech_frame,
    until,
)
from agent.voice.voice_session import VoiceSession
from agent.wake.listening_state import ListeningRules
from backend.app.core.app import create_app
from backend.app.ports.host_link_transport import HostLinkClosedError
from backend.app.ports.speech_engines import Transcript
from backend.app.services.voice_phrases import NOTICE_PROCEEDING
from backend.app.services.voice_session_service import VoiceSessionService
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import AGENT_TOKEN, WEB_TOKEN, build_test_settings
from backend.tests.tool_fakes import FakeTool, tool_call_script
from backend.tests.voice_fakes import BYTES_PER_CHARACTER, FakeRecognizer, FakeSynthesizer
from harness.engines.scripted import text_script
from shared.config.settings import VoiceSettings
from shared.domain.tools import PermissionGrade
from shared.domain.voice import ListeningState, VoiceState
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_FOLLOW_UP_SECONDS = FRAME_SECONDS * 10
_RULES = ListeningRules(
    follow_up_seconds=_FOLLOW_UP_SECONDS,
    speech_start_seconds=FRAME_SECONDS * 2,
    speech_end_seconds=FRAME_SECONDS * 3,
    no_speech_seconds=FRAME_SECONDS * 10,
    max_utterance_seconds=FRAME_SECONDS * 40,
    pre_roll_seconds=FRAME_SECONDS * 2,
    barge_in_on_speech=True,
)
_QUIET = SILENCE_FRAME


class _AgentEnd(LinkChannel):
    """메모리의 줄에서 호스트 에이전트가 잡는 끝."""

    def __init__(
        self, incoming: asyncio.Queue[str | None], outgoing: asyncio.Queue[str | None]
    ) -> None:
        self._incoming = incoming
        self._outgoing = outgoing

    async def receive_text(self) -> str:
        text = await self._incoming.get()
        if text is None:
            raise LinkClosedError
        return text

    async def send_text(self, text: str) -> None:
        self._outgoing.put_nowait(text)


class _BackendEnd:
    """메모리의 줄에서 백엔드가 잡는 끝(HostLinkTransport)."""

    def __init__(
        self, incoming: asyncio.Queue[str | None], outgoing: asyncio.Queue[str | None]
    ) -> None:
        self._incoming = incoming
        self._outgoing = outgoing

    async def receive_text(self) -> str:
        text = await self._incoming.get()
        if text is None:
            raise HostLinkClosedError
        return text

    async def send_text(self, text: str) -> None:
        self._outgoing.put_nowait(text)

    async def close(self, code: int, reason: str) -> None:
        self._outgoing.put_nowait(None)


class _MemoryConnector:
    """WebSocket 대신 메모리의 줄로 백엔드의 연결 관리에 붙는 연결기."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    @asynccontextmanager
    async def connect(self, url: str, headers: Mapping[str, str]) -> AsyncIterator[LinkChannel]:
        to_backend: asyncio.Queue[str | None] = asyncio.Queue()
        to_agent: asyncio.Queue[str | None] = asyncio.Queue()
        backend_end = _BackendEnd(to_backend, to_agent)
        serving = asyncio.create_task(self._app.state.host_connection_service.serve(backend_end))
        try:
            yield _AgentEnd(to_agent, to_backend)
        finally:
            to_backend.put_nowait(None)
            await serving


@dataclass
class _Pc:
    """한 PC에서 도는 백엔드와 호스트 에이전트."""

    app: FastAPI
    engines: ScriptedEngines
    recognizer: FakeRecognizer
    synthesizer: FakeSynthesizer
    microphone: FakeMicrophone
    speaker: FakeSpeaker
    session: VoiceSession

    def state(self) -> VoiceState:
        """백엔드가 화면에 알리는 음성 상태."""
        voice: VoiceSessionService = self.app.state.voice_session_service
        return voice.status.state

    def follow_up_seconds(self) -> float | None:
        voice: VoiceSessionService = self.app.state.voice_session_service
        return voice.status.follow_up_seconds

    async def new_conversation(self) -> str:
        async with self._client() as client:
            response = await client.post("/conversations")
        return str(response.json()["id"])

    async def messages(self, conversation_id: str) -> list[tuple[Any, ...]]:
        """대화에 기록된 메시지를 (역할, 글, 출처, 끊김)으로 내줍니다."""
        async with self._client() as client:
            body = (await client.get(f"/conversations/{conversation_id}/messages")).json()
        return [
            (item["role"], item["text"], item["source"], item["interrupted"])
            for item in body["items"]
        ]

    def _client(self) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=self.app)
        return httpx.AsyncClient(
            transport=transport, base_url="http://backend.test", headers=_HEADERS
        )


@pytest.fixture
async def pc(db_engine: AsyncEngine) -> AsyncIterator[_Pc]:
    # 1) 백엔드: 실제 서비스와 DB, 가짜 엔진과 음성 서버.
    engines = ScriptedEngines()
    recognizer = FakeRecognizer()
    synthesizer = FakeSynthesizer()
    voice = VoiceSettings(playback_margin_seconds=2.0, _env_file=None)
    app = create_app(
        build_test_settings(voice=voice),
        engine=db_engine,
        chat_engines=engines,
        recognizer=recognizer,
        synthesizer=synthesizer,
    )

    # 2) 호스트 에이전트: 실제 연결과 음성 대화, 가짜 장치.
    link = BackendLink(
        _MemoryConnector(app),
        "ws://backend.test",
        AGENT_TOKEN,
        heartbeat_seconds=60.0,
        reconnect_min_seconds=0.01,
        reconnect_max_seconds=0.04,
    )
    microphone = FakeMicrophone()
    speaker = FakeSpeaker()
    session = VoiceSession(
        link,
        microphone,
        speaker,
        FakeWakeWord(),
        FakeSpeechDetector(),
        _RULES,
        device_retry_seconds=0.01,
    )
    session.register_handlers(link.router)

    stop_event = asyncio.Event()
    tasks = [
        asyncio.create_task(link.run(stop_event)),
        asyncio.create_task(session.run(stop_event)),
    ]
    await until(lambda: link.is_connected)
    yield _Pc(app, engines, recognizer, synthesizer, microphone, speaker, session)

    # 3) 정리: 에이전트를 끝내고, 백엔드가 하던 턴과 답 뒤의 일을 마치게 합니다.
    speaker.release()
    stop_event.set()
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=5.0)
    await app.state.voice_turn_service.aclose()
    await app.state.conversation_service.drain()


async def test_spoken_question_comes_back_as_speech(pc: _Pc, db_engine: AsyncEngine) -> None:
    await assign_model(db_engine)
    pc.engines.scripts.append(text_script("지금은 **세 시**예요. ", "회의는 네 시에 있어요."))
    pc.recognizer.results.append(Transcript(text="지금 몇 시야?", confidence=0.9))
    conversation_id = await pc.new_conversation()
    first, second = speech_frame(1), speech_frame(2)

    # 마이크가 열리면 대기를 알립니다.
    await pc.microphone.hear(_QUIET)
    await until(lambda: pc.state() is VoiceState.IDLE)

    # 부르고, 말하고, 조용해집니다.
    await pc.microphone.hear(WAKE_FRAME, first, second, _QUIET, _QUIET, _QUIET)

    # 답을 끝까지 들려준 뒤에는 후속 대기로 듣는 중입니다(VO-06).
    await until(lambda: pc.follow_up_seconds() == _FOLLOW_UP_SECONDS)
    await pc.app.state.voice_turn_service.drain()
    assert pc.state() is VoiceState.LISTENING

    # 호출어 다음 소리가 그대로 음성 인식으로 갔습니다.
    assert pc.recognizer.heard == [(first + second + _QUIET * 3, SAMPLE_RATE)]
    # 문장 둘의 음성이 빠짐없이 스피커로 나갔습니다.
    sentences = ["지금은 세 시예요.", "회의는 네 시에 있어요."]
    assert pc.synthesizer.texts == sentences
    assert len(pc.speaker.played_audio()) == sum(map(len, sentences)) * BYTES_PER_CHARACTER
    assert await pc.messages(conversation_id) == [
        ("user", "지금 몇 시야?", "voice", False),
        ("assistant", "지금은 **세 시**예요. 회의는 네 시에 있어요.", "model", False),
    ]

    # 후속 대기가 지나면 대기로 돌아갑니다.
    await pc.microphone.hear(*[_QUIET] * 10)
    await until(lambda: pc.state() is VoiceState.IDLE)


async def test_speaking_over_the_answer_cuts_it_where_it_was_heard(
    pc: _Pc, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    pc.engines.scripts.append(
        text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다.")
    )
    pc.recognizer.results.append(Transcript(text="길게 말해 줘"))
    # 끼어든 말은 알아듣지 못한 것으로 둡니다.
    pc.recognizer.results.append(Transcript(text=""))
    conversation_id = await pc.new_conversation()
    await pc.microphone.hear(_QUIET)

    # 첫 문장의 첫 소리가 나는 데서 스피커를 붙잡아 둡니다.
    pc.speaker.hold()
    await pc.microphone.hear(WAKE_FRAME, speech_frame(), speech_frame(), _QUIET, _QUIET, _QUIET)
    await until(lambda: len(pc.speaker.played) == 1)
    await until(lambda: pc.state() is VoiceState.SPEAKING)

    # 프라이데이가 말하는 중에 사용자가 말을 시작합니다(VO-05).
    await pc.microphone.hear(speech_frame(3), speech_frame(4))
    assert pc.speaker.stop_count == 1
    await until(lambda: pc.state() is VoiceState.LISTENING)
    await pc.microphone.hear(_QUIET, _QUIET, _QUIET)
    await until(lambda: len(pc.recognizer.heard) == 2)
    await pc.app.state.voice_turn_service.drain()

    # 스피커는 바로 조용해졌고, 소리 내기 시작한 문장까지만 끊긴 답으로 남았습니다(VR-19).
    assert len(pc.speaker.played) == 1
    assert await pc.messages(conversation_id) == [
        ("user", "길게 말해 줘", "voice", False),
        ("assistant", "첫 문장입니다. ", "model", True),
    ]
    # 끼어든 말은 시작을 알아채기 전의 첫머리부터 넘어갔습니다.
    interrupting_audio, _rate = pc.recognizer.heard[1]
    assert interrupting_audio == speech_frame(3) + speech_frame(4) + _QUIET * 3
    await until(lambda: pc.state() is VoiceState.IDLE)


async def test_spoken_yes_without_the_wake_word_approves_the_action(
    pc: _Pc, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    tool = FakeTool("close", PermissionGrade.REVERSIBLE)
    pc.app.state.tool_registry.register(tool)
    pc.engines.scripts += [
        tool_call_script("close", '{"target": "메모장"}'),
        text_script("닫았어요."),
    ]
    pc.recognizer.results += [Transcript(text="메모장 닫아 줘"), Transcript(text="네")]
    await pc.microphone.hear(_QUIET)

    # 2등급 동작을 말로 시키면, 수행하지 않고 말로 묻습니다(VR-08).
    await pc.microphone.hear(WAKE_FRAME, speech_frame(1), speech_frame(2), _QUIET, _QUIET, _QUIET)
    await until(lambda: pc.state() is VoiceState.APPROVAL)
    # 묻는 말을 다 들려준 뒤에는 대답을 기다릴 시간만큼 호출어 없이 듣습니다.
    await until(lambda: pc.session.listening_state is ListeningState.FOLLOW_UP)
    assert tool.calls == []

    # 평소의 후속 대기보다 오래 조용했어도, 호출어 없이 한 대답을 듣습니다.
    await pc.microphone.hear(*[_QUIET] * 20)
    assert pc.session.listening_state is ListeningState.FOLLOW_UP
    await pc.microphone.hear(speech_frame(3), speech_frame(4), _QUIET, _QUIET, _QUIET)

    # 진행한다고 말한 뒤에 수행하고(VR-21), 결과를 말합니다.
    await until(lambda: pc.synthesizer.texts[-1:] == ["닫았어요."])
    await pc.app.state.voice_turn_service.drain()
    assert tool.calls == [{"target": "메모장"}]
    assert pc.synthesizer.texts[1:] == [NOTICE_PROCEEDING, "닫았어요."]
    assert pc.recognizer.heard[1] == (speech_frame(3) + speech_frame(4) + _QUIET * 3, SAMPLE_RATE)
