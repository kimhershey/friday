"""
@file test_wake_trial_end_to_end.py
@description 첫 설정 화면의 호출 연습을 호스트 에이전트와 백엔드의 실제 코드끼리 이어 확인합니다(UI-18).
@module tests.integration.test_wake_trial_end_to_end

첫 설정을 마치기 전에는 "프라이데이"를 불러도 대기 → 호출 → 응답음 → 대기로만 움직이고, 말을 넘기지
않으므로 생각 중으로 가지 않습니다. 연달아 세 번 불러도 화면의 셈(기다림 → 듣기)이 세 번 오릅니다.
첫 설정을 마치면 호출어 뒤의 말을 평소처럼 넘깁니다.

양쪽 모두 실제 코드입니다. 호스트 에이전트는 연결, 명령 실행기, 듣기 설정 처리기, 음성 대화를,
백엔드는 연결 관리, 듣기 설정, 첫 설정, 음성 상태, 음성 턴 서비스와 실제 PostgreSQL을 씁니다.
가짜인 것은 소리 장치, 호출어·말소리 감지기, 음성 인식·합성 서버이고, WebSocket은 메모리의 줄로 대신합니다.
"""

import asyncio
import itertools
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from agent.audio.wake_tone import Tone
from agent.control.command_executor import CommandExecutor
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
from agent.voice.listening_settings_control import ListeningSettingsControl
from agent.voice.voice_session import VoiceSession
from agent.wake.listening_state import ListeningRules
from agent.wake.wake_phrase import WakePhrase
from backend.app.core.app import create_app
from backend.app.ports.host_link_transport import HostLinkClosedError
from backend.app.ports.speech_engines import Transcript
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY
from backend.app.services.voice_session_service import VoiceSessionService
from backend.tests.conftest import AGENT_TOKEN, WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import FakeRecognizer, FakeSynthesizer
from shared.config.settings import VoiceSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.voice import VoiceState
from shared.protocol.host_control import CAPABILITY_CONTROL, NoArguments
from shared.protocol.host_listening import (
    COMMAND_LISTENING_SET,
    COMMAND_LISTENING_STATUS,
    ListeningSetArguments,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
# 호출 연습에서 듣는 모습을 보이는 시간: 4토막.
_HOLD_FRAMES = 4
_RULES = ListeningRules(
    follow_up_seconds=FRAME_SECONDS * 10,
    speech_start_seconds=FRAME_SECONDS * 2,
    speech_end_seconds=FRAME_SECONDS * 3,
    no_speech_seconds=FRAME_SECONDS * 10,
    max_utterance_seconds=FRAME_SECONDS * 40,
    pre_roll_seconds=FRAME_SECONDS * 2,
    barge_in_on_speech=True,
    wake_trial_hold_seconds=FRAME_SECONDS * _HOLD_FRAMES,
)
_QUIET = SILENCE_FRAME
_TONE = Tone(audio=b"ding", sample_rate=SAMPLE_RATE)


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


def _wake_count(states: list[VoiceState]) -> int:
    """첫 설정 화면이 세는 것과 같이, 기다림에서 듣기로 바뀐 횟수를 셉니다(최대 3)."""
    count = 0
    for previous, current in itertools.pairwise(states):
        is_wake = previous is VoiceState.IDLE and current is VoiceState.LISTENING
        if is_wake:
            count = min(3, count + 1)
    return count


@dataclass
class _Pc:
    """한 PC에서 도는 백엔드와 호스트 에이전트."""

    app: FastAPI
    recognizer: FakeRecognizer
    microphone: FakeMicrophone
    speaker: FakeSpeaker
    session: VoiceSession
    states: list[VoiceState]

    def state(self) -> VoiceState:
        voice: VoiceSessionService = self.app.state.voice_session_service
        return voice.status.state

    def tone_count(self) -> int:
        return sum(1 for audio, _rate in self.speaker.played if audio == _TONE.audio)

    async def complete_setup(self) -> int:
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://backend.test", headers=_HEADERS
        ) as client:
            response = await client.post("/setup/complete")
        return response.status_code


async def _set_completed(db_engine: AsyncEngine, *, is_completed: bool) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        settings = SettingsRepository(session)
        if is_completed:
            await settings.set(SETUP_COMPLETED_SETTING_KEY, "2026-12-01T00:00:00+00:00")
        else:
            await settings.delete(SETUP_COMPLETED_SETTING_KEY)


@pytest.fixture
async def pc(db_engine: AsyncEngine) -> AsyncIterator[_Pc]:
    # 0) 첫 설정을 마치기 전입니다.
    await _set_completed(db_engine, is_completed=False)

    # 1) 백엔드: 실제 서비스와 DB, 가짜 음성 서버.
    recognizer = FakeRecognizer()
    app = create_app(
        build_test_settings(voice=VoiceSettings(playback_margin_seconds=2.0, _env_file=None)),
        engine=db_engine,
        recognizer=recognizer,
        synthesizer=FakeSynthesizer(),
    )
    states: list[VoiceState] = []
    voice: VoiceSessionService = app.state.voice_session_service
    voice.add_status_listener(lambda status: states.append(status.state))

    # 2) 호스트 에이전트: 실제 연결, 명령 실행기, 듣기 설정 처리기, 음성 대화. 장치와 감지기는 가짜입니다.
    link = BackendLink(
        _MemoryConnector(app),
        "ws://backend.test",
        AGENT_TOKEN,
        capabilities=[CAPABILITY_CONTROL],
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
        wake_tone=_TONE,
    )
    session.register_handlers(link.router)

    async def send_result(kind: str, payload: BaseModel, reply_to: str) -> None:
        await link.send(kind, payload, reply_to=reply_to)

    settings_control = ListeningSettingsControl(
        session=session, detectors=[], base_threshold=0.5, phrase=WakePhrase()
    )
    executor = CommandExecutor(send_result)
    executor.register(COMMAND_LISTENING_STATUS, NoArguments, settings_control.status)
    executor.register(COMMAND_LISTENING_SET, ListeningSetArguments, settings_control.change)
    executor.attach(link.router)

    stop_event = asyncio.Event()
    tasks = [
        asyncio.create_task(link.run(stop_event)),
        asyncio.create_task(session.run(stop_event)),
    ]
    await until(lambda: link.is_connected)
    yield _Pc(app, recognizer, microphone, speaker, session, states)

    # 3) 정리.
    speaker.release()
    stop_event.set()
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=5.0)
    await executor.aclose()
    await app.state.listening_settings_service.aclose()
    await app.state.voice_turn_service.aclose()
    await _set_completed(db_engine, is_completed=False)


async def test_three_calls_in_a_row_on_the_first_run_screen(pc: _Pc) -> None:
    # 1) 붙자마자 백엔드가 호출 연습을 켭니다.
    await until(lambda: pc.session.is_wake_trial)
    await pc.microphone.hear(_QUIET)
    await until(lambda: pc.state() is VoiceState.IDLE)

    # 2) "프라이데이"를 세 번 연달아 부릅니다. 매번 듣는 모습이 끝나 대기로 돌아오자마자 다시 부릅니다.
    for _ in range(3):
        await pc.microphone.hear(WAKE_FRAME)
        await until(lambda: pc.state() is VoiceState.LISTENING)
        await pc.microphone.hear(*[_QUIET] * _HOLD_FRAMES)
        await until(lambda: pc.state() is VoiceState.IDLE)

    # 3) 세 번 모두 응답음이 났고, 화면의 셈은 3입니다. 생각 중으로 가지 않았고 말도 넘기지 않았습니다.
    await until(lambda: pc.tone_count() == 3)
    assert _wake_count(pc.states) == 3
    assert VoiceState.THINKING not in pc.states
    assert pc.recognizer.heard == []


async def test_a_call_with_a_command_on_the_first_run_screen_only_chimes(pc: _Pc) -> None:
    await until(lambda: pc.session.is_wake_trial)
    await pc.microphone.hear(_QUIET)
    await until(lambda: pc.state() is VoiceState.IDLE)

    # "프라이데이, 메모장 열어"처럼 이어 말해도 응답음만 내고 말은 넘기지 않습니다.
    await pc.microphone.hear(WAKE_FRAME, speech_frame(1), speech_frame(2), *[_QUIET] * 6)
    await until(lambda: pc.state() is VoiceState.IDLE)

    assert pc.tone_count() == 1
    assert VoiceState.THINKING not in pc.states
    assert pc.recognizer.heard == []


async def test_after_completing_the_setup_a_call_is_heard_as_usual(pc: _Pc) -> None:
    await until(lambda: pc.session.is_wake_trial)
    await pc.microphone.hear(_QUIET)

    # 1) 시작을 누르면(첫 설정을 마치면) 호출 연습이 꺼집니다.
    assert await pc.complete_setup() == 200
    await until(lambda: not pc.session.is_wake_trial)

    # 2) 이제 호출어 뒤의 말을 넘깁니다. 알아듣지 못한 말로 두어 모델은 부르지 않습니다.
    pc.recognizer.results.append(Transcript(text=""))
    first, second = speech_frame(1), speech_frame(2)
    await pc.microphone.hear(WAKE_FRAME, first, second, _QUIET, _QUIET, _QUIET)
    await until(lambda: len(pc.recognizer.heard) == 1)
    await pc.app.state.voice_turn_service.drain()
    await until(lambda: pc.state() is VoiceState.IDLE)

    assert pc.recognizer.heard == [(first + second + _QUIET * 3, SAMPLE_RATE)]
    assert VoiceState.THINKING in pc.states
