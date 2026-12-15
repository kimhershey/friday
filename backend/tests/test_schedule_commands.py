"""
@file test_schedule_commands.py
@description 시각이 된 명령 예약을 사람 없이 수행하고 결과를 기록하는 서비스를 확인합니다(SC-04).
@module backend.tests.test_schedule_commands
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.ports.chat_engines import EngineState
from backend.app.services.power_off_service import PowerOffService
from backend.app.services.schedule_command_service import ScheduleCommandService
from backend.app.services.schedule_notice_phrases import (
    AFTER_BUSY,
    AFTER_FAILED,
    AFTER_IN_USE,
    AFTER_PUT_BACK,
    AFTER_UNKNOWN,
    SUMMARY_NOT_READY,
    SUMMARY_POWER_DONE,
    SUMMARY_POWER_FAILED,
    SUMMARY_RESTARTED,
    SUMMARY_TIMED_OUT,
)
from backend.app.services.tool_grading import UNATTENDED_TOOL_REASON
from backend.tests.chat_fakes import AnswerHold, ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.report_fakes import forget_reports
from backend.tests.tool_fakes import tool_call_script
from backend.tests.voice_fakes import FakeAgentLink, FakeSynthesizer
from harness.engines.scripted import text_script
from harness.messages import BlockKind, Role, TextPart
from shared.config.settings import ScheduleClockSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRow, ScheduleRunRow
from shared.domain.schedules import RunStatus
from shared.domain.voice import ListeningState, SpeechEndReason
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_INPUT_IDLE,
    COMMAND_POWER_RUN,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
    InputIdleData,
    PowerAction,
    PowerData,
)
from shared.protocol.host_link import (
    KIND_SPEECH_END,
    KIND_SPEECH_FINISHED,
    KIND_VOICE_LISTENING,
    SpeechFinished,
    VoiceListening,
)
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_COMMAND = "오늘 아침 주요 뉴스를 찾아 요약해서 읽어 줘"
_ANSWER = "오늘은 눈 소식이 가장 큰 뉴스예요."
# 보통의 테스트가 쓰는 시간 한도. 느린 CI에서도 한도에 걸리지 않게 넉넉히 둡니다.
_ROOMY_LIMIT_SECONDS = 60.0
# 시간 초과를 보는 테스트만 쓰는 짧은 한도.
_SHORT_LIMIT = pytest.mark.parametrize("command_timeout", [0.3], indirect=True)


class _Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def synthesizer() -> FakeSynthesizer:
    return FakeSynthesizer()


@pytest.fixture
def command_timeout(request: pytest.FixtureRequest) -> float:
    """
    명령 예약 하나를 수행하는 시간의 한도(초).

    시간 초과를 보는 테스트만 _SHORT_LIMIT로 짧게 잡습니다. 나머지는 느린 기계에서도
    한도에 걸리지 않게 넉넉히 둡니다.
    """
    limit: float = getattr(request, "param", _ROOMY_LIMIT_SECONDS)
    return limit


@pytest.fixture
def app(
    db_engine: AsyncEngine,
    engines: ScriptedEngines,
    synthesizer: FakeSynthesizer,
    command_timeout: float,
) -> FastAPI:
    schedules = ScheduleClockSettings(
        command_wait_seconds=600,
        command_retry_seconds=10,
        command_timeout_seconds=command_timeout,
        _env_file=None,
    )
    return create_app(
        build_test_settings(schedules=schedules),
        engine=db_engine,
        chat_engines=engines,
        synthesizer=synthesizer,
    )


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    await forget_reports(factory)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    yield factory
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRunRow))
    await forget_reports(factory)


@pytest.fixture
async def commands(app: FastAPI, session_factory: SessionFactory) -> AsyncIterator[Any]:
    service: ScheduleCommandService = app.state.schedule_command_service
    yield service
    await service.aclose()
    await app.state.schedule_notice_service.aclose()
    await app.state.conversation_service.drain()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _add(factory: SessionFactory, **values: Any) -> uuid.UUID:
    """시각이 된 명령 예약의 수행 기록 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "command",
        "title": "아침 뉴스 요약",
        "command": _COMMAND,
        "expected_at": datetime.now(UTC),
        "status": RunStatus.PENDING.value,
    }
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).add_run(ScheduleRunRow(**{**defaults, **values}))
        return run.id


async def _get(factory: SessionFactory, run_id: uuid.UUID) -> ScheduleRunRow:
    async with session_scope(factory) as session:
        run = await SchedulesRepository(session).get_run(run_id)
        assert run is not None
        return run


async def _activities(client: httpx.AsyncClient, command: str) -> list[dict[str, Any]]:
    """그 명령이 남긴 활동 기록을 오래된 것부터 내줍니다. 명령은 테스트마다 다르게 적습니다."""
    response = await client.get("/activities", params={"limit": 200})
    assert response.status_code == 200
    mine = [item for item in response.json()["items"] if item["request_text"] == command]
    return list(reversed(mine))


def _tool_results(engines: ScriptedEngines) -> list[str]:
    """모델에 마지막으로 보낸 요청에 든 도구 결과의 글을 내줍니다."""
    request = engines.engines[-1].requests[-1]
    return [message.plain_text for message in request.messages if message.role is Role.TOOL]


# ── 수행과 기록 ────────────────────────────────────────────


async def test_a_due_command_runs_without_anyone_and_its_result_is_kept(
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    client: httpx.AsyncClient,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.extend([tool_call_script("get_current_time"), text_script(_ANSWER)])
    command = f"{_COMMAND} {uuid.uuid4().hex[:8]}"
    run_id = await _add(session_factory, command=command)
    conversations_before = (await client.get("/conversations")).json()["items"]

    await commands.tick()
    await commands.drain()

    run = await _get(session_factory, run_id)
    assert (run.status, run.result_summary) == (RunStatus.SUCCEEDED.value, _ANSWER)
    assert run.finished_at is not None

    # 모델에는 시킨 일과 예약의 이름을 알리고, 사람이 없어도 되는 도구만 알려 줍니다.
    request = engines.engines[-1].requests[0]
    asked = request.messages[-1]
    assert asked.plain_text == command
    events = [
        part.text
        for part in asked.parts
        if isinstance(part, TextPart) and part.block is BlockKind.EVENT
    ]
    assert len(events) == 1
    assert '"아침 뉴스 요약"' in events[0]
    names = [tool.name for tool in request.tools]
    assert "get_current_time" in names
    assert "web_search" in names
    # 허락한 등급을 넘는 도구도 알려 줍니다. 부르면 거부하고 실패로 남깁니다(아래 시험).
    assert "save_memory" in names

    # 도구를 쓴 것은 무인 실행으로 활동 기록에 남습니다.
    [record] = await _activities(client, command)
    assert (record["tool_name"], record["outcome"]) == ("get_current_time", "succeeded")
    assert record["request_channel"] == "unattended"
    # 대화 기록에는 남기지 않습니다.
    assert (await client.get("/conversations")).json()["items"] == conversations_before


async def test_a_command_uses_tools_only_up_to_the_grade_it_was_given(
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    client: httpx.AsyncClient,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    fact = f"아침에는 뉴스를 듣는다 {uuid.uuid4().hex[:8]}"
    save = tool_call_script("save_memory", json.dumps({"text": fact}, ensure_ascii=False))
    engines.scripts.extend(
        [save, text_script("기억하지 못했어요."), save, text_script("기억했어요.")]
    )

    # 0등급만 허락한 예약: 기억을 바꾸는 도구는 수행하지 않고 까닭을 모델에 돌려줍니다.
    command = f"이건 기억해 둬 {uuid.uuid4().hex[:8]}"
    refused_run = await _add(session_factory, command=command, unattended_grade=0)
    await commands.tick()
    await commands.drain()
    assert UNATTENDED_TOOL_REASON in _tool_results(engines)[0]
    # 모델이 무어라 답했든, 거부된 동작이 있으면 성공이 아니라 하지 못한 까닭을 남깁니다.
    run = await _get(session_factory, refused_run)
    assert run.status == RunStatus.FAILED.value
    assert run.result_summary is not None
    assert "허락한 등급" in run.result_summary

    # 1등급까지 허락한 예약: 같은 도구를 묻지 않고 수행합니다.
    await _add(session_factory, command=command, unattended_grade=1)
    await commands.tick()
    await commands.drain()

    outcomes = [(item["tool_name"], item["outcome"]) for item in await _activities(client, command)]
    assert outcomes == [("save_memory", "refused"), ("save_memory", "succeeded")]
    memories = (await client.get("/memories")).json()["items"]
    saved = [item for item in memories if item["text"] == fact]
    assert len(saved) == 1
    await client.delete(f"/memories/{saved[0]['id']}")


async def test_commands_run_one_at_a_time_in_the_order_they_came(
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    hold = AnswerHold(after_chunks=0)
    engines.holds.append(hold)
    engines.scripts.extend([text_script("첫째 결과예요."), text_script("둘째 결과예요.")])
    first = await _add(session_factory, title="첫째")
    second = await _add(session_factory, title="둘째")

    await commands.tick()
    await asyncio.wait_for(hold.reached.wait(), 5)
    await commands.tick()
    assert (await _get(session_factory, first)).status == RunStatus.RUNNING.value
    assert (await _get(session_factory, second)).status == RunStatus.PENDING.value

    hold.release.set()
    await commands.drain()
    await commands.tick()
    await commands.drain()
    assert (await _get(session_factory, first)).result_summary == "첫째 결과예요."
    assert (await _get(session_factory, second)).result_summary == "둘째 결과예요."


# ── 수행하지 못한 때 ─────────────────────────────────────────


async def test_a_command_waits_for_the_model_and_gives_up_after_a_while(
    app: FastAPI,
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    clock = _Clock()
    service = ScheduleCommandService(
        session_factory=session_factory,
        turns=app.state.unattended_turn_service,
        power_off=PowerOffService(
            host=app.state.host_control_service, schedules=app.state.schedule_service
        ),
        notices=app.state.schedule_notice_service,
        settings=ScheduleClockSettings(
            command_wait_seconds=600, command_retry_seconds=10, _env_file=None
        ),
        now=clock,
    )
    engines.engine_state = EngineState.LOADING
    run_id = await _add(session_factory, created_at=clock.now)

    # 모델을 올리는 중이면 기다리는 중으로 되돌리고, 조금 뒤에 다시 해 봅니다.
    await service.tick()
    await service.drain()
    assert (await _get(session_factory, run_id)).status == RunStatus.PENDING.value
    clock.now += timedelta(seconds=5)
    await service.tick()
    assert (await _get(session_factory, run_id)).status == RunStatus.PENDING.value

    # 모델이 올라오면 그때 수행합니다.
    engines.engine_state = EngineState.READY
    engines.scripts.append(text_script(_ANSWER))
    clock.now += timedelta(seconds=6)
    await service.tick()
    await service.drain()
    assert (await _get(session_factory, run_id)).status == RunStatus.SUCCEEDED.value

    # 끝내 올라오지 않으면 실패로 남깁니다.
    engines.engine_state = EngineState.DOWN
    late = await _add(session_factory, created_at=clock.now - timedelta(seconds=601))
    clock.now += timedelta(seconds=11)
    await service.tick()
    await service.drain()
    run = await _get(session_factory, late)
    assert (run.status, run.result_summary) == (RunStatus.FAILED.value, SUMMARY_NOT_READY)


@_SHORT_LIMIT
async def test_a_command_that_takes_too_long_is_stopped(
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.holds.append(AnswerHold(after_chunks=0))
    engines.scripts.append(text_script(_ANSWER))
    run_id = await _add(session_factory)

    await commands.tick()
    await commands.drain()

    run = await _get(session_factory, run_id)
    assert (run.status, run.result_summary) == (RunStatus.FAILED.value, SUMMARY_TIMED_OUT)


async def test_a_command_cut_off_by_a_restart_is_not_run_again(
    commands: ScheduleCommandService, engines: ScriptedEngines, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, status=RunStatus.RUNNING.value)

    assert await commands.close_stale() == 1
    await commands.tick()
    await commands.drain()

    run = await _get(session_factory, run_id)
    assert (run.status, run.result_summary) == (RunStatus.FAILED.value, SUMMARY_RESTARTED)
    assert engines.engines == []


# ── 결과 알리기 ────────────────────────────────────────────


async def test_the_result_is_read_aloud_when_friday_may_speak(
    app: FastAPI,
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
    db_engine: AsyncEngine,
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script(_ANSWER))
    await _add(session_factory)
    agent = FakeAgentLink()
    serving = asyncio.create_task(app.state.host_connection_service.serve(agent))
    await agent.hello()

    try:
        await commands.tick()
        await commands.drain()
        notices = app.state.schedule_notice_service

        # 사용자가 말하는 중이면 끼어들지 않고 기다립니다.
        await agent.send(KIND_VOICE_LISTENING, VoiceListening(state=ListeningState.LISTENING))
        await agent.sync()
        await notices.tick()
        assert synthesizer.texts == []

        await agent.send(KIND_VOICE_LISTENING, VoiceListening(state=ListeningState.STANDBY))
        await agent.sync()
        await notices.tick()
        while True:
            envelope = await agent.receive()
            if envelope.kind == KIND_SPEECH_END:
                break
        finished = SpeechFinished(
            speech_id=envelope.payload["speech_id"], reason=SpeechEndReason.COMPLETED
        )
        await agent.send(KIND_SPEECH_FINISHED, finished)
        await agent.sync()
        await notices.drain()

        assert synthesizer.texts == [f"예약해 둔 아침 뉴스 요약 결과입니다. {_ANSWER}"]
    finally:
        agent.disconnect()
        await serving


# ── 전원 예약 (PW-01) ────────────────────────────────────────


async def test_a_due_power_schedule_is_carried_out_without_asking_again(
    app: FastAPI,
    commands: ScheduleCommandService,
    session_factory: SessionFactory,
) -> None:
    run_id = await _add(session_factory, kind="power", title="PC 종료", command="shutdown")
    agent = FakeAgentLink()
    serving = asyncio.create_task(app.state.host_connection_service.serve(agent))
    await agent.hello(capabilities=(CAPABILITY_CONTROL,))

    try:
        await commands.tick()
        request = await agent.receive()
        accepted = PowerData(action=PowerAction.SHUTDOWN, delay_seconds=8)
        await agent.send(
            KIND_CONTROL_RESULT,
            ControlResult(ok=True, data=accepted.model_dump(mode="json")),
            reply_to=request.id,
        )
        await commands.drain()

        # 승인은 예약을 맞출 때 받았으므로, 그 시각에는 묻지 않고 호스트 에이전트에 시킵니다.
        assert request.payload["command"] == COMMAND_POWER_RUN
        assert request.payload["arguments"] == {"action": "shutdown"}
        assert app.state.approval_service.pending == ()
        run = await _get(session_factory, run_id)
        assert (run.status, run.result_summary) == (RunStatus.SUCCEEDED.value, SUMMARY_POWER_DONE)
    finally:
        agent.disconnect()
        await serving


async def test_a_due_shutdown_becomes_hibernation_when_an_alarm_must_wake_the_pc(
    app: FastAPI,
    commands: ScheduleCommandService,
    synthesizer: FakeSynthesizer,
    session_factory: SessionFactory,
) -> None:
    # 내일 아침 7시(서울)에 PC를 깨워 울리는 알람이 남아 있습니다.
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    async with session_scope(session_factory) as session:
        await SchedulesRepository(session).add(
            ScheduleRow(
                kind="alarm",
                title="기상",
                repeat="daily",
                at_time=time(7),
                weekdays=[],
                wakes_pc=True,
                next_run_at=tomorrow,
            )
        )
    run_id = await _add(session_factory, kind="power", title="PC 종료", command="shutdown")
    agent = FakeAgentLink()
    serving = asyncio.create_task(app.state.host_connection_service.serve(agent))
    await agent.hello(capabilities=(CAPABILITY_CONTROL,))

    try:
        await commands.tick()
        request = await agent.receive()
        accepted = PowerData(action=PowerAction.HIBERNATE, delay_seconds=8)
        await agent.send(
            KIND_CONTROL_RESULT,
            ControlResult(ok=True, data=accepted.model_dump(mode="json")),
            reply_to=request.id,
        )
        await commands.drain()

        # 완전히 끄면 알람이 PC를 깨우지 못하므로 최대 절전으로 내리고, 까닭을 기록에 남깁니다(PW-02).
        assert request.payload["arguments"] == {"action": "hibernate"}
        run = await _get(session_factory, run_id)
        assert run.status == RunStatus.SUCCEEDED.value
        assert run.result_summary is not None
        assert run.result_summary.startswith(SUMMARY_POWER_DONE)
        assert "'기상' 예약이 있어, 완전히 끄지 않고 최대 절전으로 내립니다." in run.result_summary
    finally:
        agent.disconnect()
        await serving
        async with session_scope(session_factory) as session:
            await session.execute(delete(ScheduleRow))


async def test_a_power_schedule_fails_when_the_host_agent_is_away(
    commands: ScheduleCommandService, engines: ScriptedEngines, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, kind="power", title="PC 종료", command="shutdown")

    await commands.tick()
    await commands.drain()

    run = await _get(session_factory, run_id)
    assert (run.status, run.result_summary) == (RunStatus.FAILED.value, SUMMARY_POWER_FAILED)
    # 전원 예약은 모델을 쓰지 않습니다.
    assert engines.engines == []


# ── 끝나면 다시 끄기 (PW-04) ─────────────────────────────────────


class _PutBack:
    """ "끝나면 다시 끄기"를 고른 명령 예약 하나를 돌리고, 호스트 에이전트 노릇을 하는 준비물."""

    def __init__(self, app: FastAPI, commands: ScheduleCommandService) -> None:
        self.app = app
        self.commands = commands
        self.agent = FakeAgentLink()
        self.announced: list[str] = []
        self._serving: asyncio.Task[None] | None = None

    async def connect(self) -> None:
        self._serving = asyncio.create_task(
            self.app.state.host_connection_service.serve(self.agent)
        )
        await self.agent.hello(capabilities=(CAPABILITY_CONTROL,))

    async def close(self) -> None:
        self.agent.disconnect()
        if self._serving is not None:
            await self._serving

    async def answer(self, command: str, reply: BaseModel | ControlErrorCode) -> dict[str, Any]:
        """호스트 에이전트가 받은 다음 명령이 맞는지 보고 답합니다. 받은 인자를 돌려줍니다."""
        request = await self.agent.receive()
        assert request.payload["command"] == command
        if isinstance(reply, ControlErrorCode):
            result = ControlResult(ok=False, error_code=reply, error_detail="할 수 없습니다.")
        else:
            result = ControlResult(ok=True, data=reply.model_dump(mode="json"))
        await self.agent.send(KIND_CONTROL_RESULT, result, reply_to=request.id)
        arguments: dict[str, Any] = request.payload["arguments"]
        return arguments


@pytest.fixture
async def put_back(
    app: FastAPI,
    commands: ScheduleCommandService,
    engines: ScriptedEngines,
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[_PutBack]:
    await assign_model(db_engine)
    engines.scripts.append(text_script(_ANSWER))
    kit = _PutBack(app, commands)
    monkeypatch.setattr(app.state.schedule_notice_service, "announce", kit.announced.append)
    await kit.connect()
    yield kit
    await kit.close()


async def test_the_pc_goes_back_to_hibernation_after_the_command_when_nobody_uses_it(
    put_back: _PutBack, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, shuts_down_after=True)

    await put_back.commands.tick()
    await put_back.answer(COMMAND_INPUT_IDLE, InputIdleData(idle_seconds=3600))
    accepted = PowerData(action=PowerAction.HIBERNATE, delay_seconds=8)
    sent = await put_back.answer(COMMAND_POWER_RUN, accepted)
    await put_back.commands.drain()

    # 완전히 끄지 않고 최대 절전으로 내립니다(다음 예약이 PC를 깨울 수 있게).
    assert sent == {"action": "hibernate"}
    run = await _get(session_factory, run_id)
    assert run.status == RunStatus.SUCCEEDED.value
    assert run.result_summary == f"{_ANSWER} {AFTER_PUT_BACK[PowerAction.HIBERNATE]}"
    # 들을 사람이 없으므로 결과를 말하지 않습니다.
    assert put_back.announced == []


async def test_the_pc_is_left_on_while_someone_uses_it(
    put_back: _PutBack, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, shuts_down_after=True)

    await put_back.commands.tick()
    # 2분 전에 키보드나 마우스를 썼습니다(기준은 5분).
    await put_back.answer(COMMAND_INPUT_IDLE, InputIdleData(idle_seconds=120))
    await put_back.commands.drain()

    assert put_back.agent.pending_kinds() == []
    run = await _get(session_factory, run_id)
    assert run.result_summary == f"{_ANSWER} {AFTER_IN_USE}"
    # PC 앞에 사람이 있으므로 결과를 말합니다. 끄지 않은 까닭은 기록에만 남깁니다.
    assert put_back.announced == [f"예약해 둔 아침 뉴스 요약 결과입니다. {_ANSWER}"]


async def test_a_pc_without_hibernation_goes_back_to_sleep(
    put_back: _PutBack, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory, shuts_down_after=True)

    await put_back.commands.tick()
    await put_back.answer(COMMAND_INPUT_IDLE, InputIdleData(idle_seconds=3600))
    first = await put_back.answer(COMMAND_POWER_RUN, ControlErrorCode.UNSUPPORTED)
    accepted = PowerData(action=PowerAction.SLEEP, delay_seconds=8)
    second = await put_back.answer(COMMAND_POWER_RUN, accepted)
    await put_back.commands.drain()

    assert (first, second) == ({"action": "hibernate"}, {"action": "sleep"})
    run = await _get(session_factory, run_id)
    assert run.result_summary == f"{_ANSWER} {AFTER_PUT_BACK[PowerAction.SLEEP]}"


async def test_the_pc_is_left_on_when_it_cannot_tell_or_cannot_go_down(
    put_back: _PutBack, session_factory: SessionFactory, engines: ScriptedEngines
) -> None:
    # 1) 입력이 없던 시간을 재지 못하는 PC: 쓰고 있는지 알 수 없으므로 끄지 않습니다.
    unknown = await _add(session_factory, shuts_down_after=True)
    await put_back.commands.tick()
    await put_back.answer(COMMAND_INPUT_IDLE, ControlErrorCode.UNSUPPORTED)
    await put_back.commands.drain()
    assert put_back.agent.pending_kinds() == []
    assert (await _get(session_factory, unknown)).result_summary == f"{_ANSWER} {AFTER_UNKNOWN}"

    # 2) 최대 절전도 절전도 쓸 수 없는 PC: 끄지 못했다고 남깁니다. 완전히 끄지는 않습니다.
    engines.scripts.append(text_script(_ANSWER))
    failed = await _add(session_factory, shuts_down_after=True)
    await put_back.commands.tick()
    await put_back.answer(COMMAND_INPUT_IDLE, InputIdleData(idle_seconds=3600))
    await put_back.answer(COMMAND_POWER_RUN, ControlErrorCode.UNSUPPORTED)
    await put_back.answer(COMMAND_POWER_RUN, ControlErrorCode.UNSUPPORTED)
    await put_back.commands.drain()
    assert put_back.agent.pending_kinds() == []
    assert (await _get(session_factory, failed)).result_summary == f"{_ANSWER} {AFTER_FAILED}"
    assert len(put_back.announced) == 2


async def test_the_pc_is_left_on_while_another_schedule_rings_or_waits(
    put_back: _PutBack, session_factory: SessionFactory
) -> None:
    await _add(
        session_factory,
        kind="alarm",
        title="기상",
        command=None,
        status=RunStatus.RINGING.value,
        ring_at=datetime.now(UTC),
    )
    run_id = await _add(session_factory, shuts_down_after=True)

    await put_back.commands.tick()
    await put_back.commands.drain()

    # 호스트 에이전트에 묻지도, 시키지도 않습니다.
    assert put_back.agent.pending_kinds() == []
    assert (await _get(session_factory, run_id)).result_summary == f"{_ANSWER} {AFTER_BUSY}"


@_SHORT_LIMIT
async def test_the_pc_also_goes_back_down_after_a_command_that_failed(
    put_back: _PutBack, engines: ScriptedEngines, session_factory: SessionFactory
) -> None:
    # 답을 주지 않아 정해 둔 시간(_SHORT_LIMIT)을 넘기는 모델.
    engines.holds.append(AnswerHold(after_chunks=0))
    run_id = await _add(session_factory, shuts_down_after=True)

    await put_back.commands.tick()
    await put_back.answer(COMMAND_INPUT_IDLE, InputIdleData(idle_seconds=3600))
    accepted = PowerData(action=PowerAction.HIBERNATE, delay_seconds=8)
    await put_back.answer(COMMAND_POWER_RUN, accepted)
    await put_back.commands.drain()

    run = await _get(session_factory, run_id)
    assert run.status == RunStatus.FAILED.value
    expected = f"{SUMMARY_TIMED_OUT} {AFTER_PUT_BACK[PowerAction.HIBERNATE]}"
    assert run.result_summary == expected


async def test_a_command_that_was_not_asked_to_never_touches_the_power(
    put_back: _PutBack, session_factory: SessionFactory
) -> None:
    run_id = await _add(session_factory)

    await put_back.commands.tick()
    await put_back.commands.drain()

    assert put_back.agent.pending_kinds() == []
    assert (await _get(session_factory, run_id)).result_summary == _ANSWER
