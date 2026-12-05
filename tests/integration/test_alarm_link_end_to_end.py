"""
@file test_alarm_link_end_to_end.py
@description IF-08을 실제 WebSocket으로 이어, 작업 실행기가 알린 알람이 호스트 에이전트에서 울리고 그치는지 확인합니다(SC-02).
@module tests.integration.test_alarm_link_end_to_end

작업 실행기의 듣는 쪽, 호스트 에이전트의 연결과 알람 재생기를 그대로 쓰고 스피커만 가짜로 둡니다.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from agent.audio.alarm_player import AlarmPlayer
from agent.link.scheduler_link import SchedulerLink
from agent.link.websocket_connector import WebSocketConnector
from agent.tests.voice_fakes import FakeSpeaker
from scheduler.link.agent_server import AgentLinkServer
from shared.config.settings import AlarmSettings, SchedulerAgentLinkSettings
from shared.protocol.alarm_link import RingingAlarm

_TOKEN = "s" * 43


def _alarm() -> RingingAlarm:
    return RingingAlarm(run_id="run-1", title="기상", ringing_since=datetime.now(UTC))


async def _until(condition: object) -> None:
    assert callable(condition)
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


@dataclass
class _Rig:
    """이어 놓은 양쪽."""

    server: AgentLinkServer
    link: SchedulerLink
    player: AlarmPlayer
    speaker: FakeSpeaker


@pytest.fixture
async def rig() -> AsyncIterator[_Rig]:
    server = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    stop_event = asyncio.Event()
    serving = asyncio.create_task(server.run(stop_event))
    await server.wait_listening()

    speaker = FakeSpeaker()
    player = AlarmPlayer(
        speaker=speaker, settings=AlarmSettings(_env_file=None), cycle_seconds=0.02
    )
    link = SchedulerLink(
        connector=WebSocketConnector(),
        settings=SchedulerAgentLinkSettings(
            token=_TOKEN, port=server.port, reconnect_min_seconds=0.05, _env_file=None
        ),
        on_alarms=player.set_alarms,
    )
    tasks = [asyncio.create_task(link.run(stop_event)), asyncio.create_task(player.run(stop_event))]
    await _until(lambda: link.is_connected)

    yield _Rig(server=server, link=link, player=player, speaker=speaker)

    stop_event.set()
    await asyncio.gather(serving, *tasks)


async def test_an_alarm_rings_on_the_agent_and_stops_when_answered(rig: _Rig) -> None:
    await rig.server.show([_alarm()])
    await _until(lambda: len(rig.speaker.played) >= 2)

    await rig.server.show([])
    await _until(lambda: not rig.player.is_ringing and rig.speaker.stop_count >= 1)
    count = len(rig.speaker.played)
    await asyncio.sleep(0.1)

    assert len(rig.speaker.played) == count


async def test_an_agent_that_connects_late_is_told_what_is_ringing() -> None:
    server = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    stop_event = asyncio.Event()
    serving = asyncio.create_task(server.run(stop_event))
    await server.wait_listening()
    await server.show([_alarm()])

    received: list[int] = []
    link = SchedulerLink(
        connector=WebSocketConnector(),
        settings=SchedulerAgentLinkSettings(token=_TOKEN, port=server.port, _env_file=None),
        on_alarms=lambda alarms: received.append(len(alarms)),
    )
    running = asyncio.create_task(link.run(stop_event))
    await _until(lambda: received == [1])

    stop_event.set()
    await asyncio.gather(serving, running)


async def test_the_agent_keeps_trying_until_the_scheduler_is_up() -> None:
    # 아직 아무도 듣지 않는 포트에 붙으려다, 듣기 시작하면 붙습니다.
    probe = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    probe_stop = asyncio.Event()
    probing = asyncio.create_task(probe.run(probe_stop))
    await probe.wait_listening()
    port = probe.port
    probe_stop.set()
    await probing

    received: list[int] = []
    stop_event = asyncio.Event()
    link = SchedulerLink(
        connector=WebSocketConnector(open_timeout_seconds=1),
        settings=SchedulerAgentLinkSettings(
            token=_TOKEN,
            port=port,
            reconnect_min_seconds=0.05,
            reconnect_max_seconds=0.1,
            _env_file=None,
        ),
        on_alarms=lambda alarms: received.append(len(alarms)),
    )
    running = asyncio.create_task(link.run(stop_event))
    await asyncio.sleep(0.2)
    assert not link.is_connected

    server = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=port, _env_file=None))
    serving = asyncio.create_task(server.run(stop_event))
    await _until(lambda: received == [0])

    stop_event.set()
    await asyncio.gather(serving, running)


async def test_a_wrong_token_never_connects() -> None:
    server = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    stop_event = asyncio.Event()
    serving = asyncio.create_task(server.run(stop_event))
    await server.wait_listening()
    await server.show([_alarm()])

    received: list[int] = []
    link = SchedulerLink(
        connector=WebSocketConnector(),
        settings=SchedulerAgentLinkSettings(
            token="x" * 43, port=server.port, reconnect_min_seconds=0.05, _env_file=None
        ),
        on_alarms=lambda alarms: received.append(len(alarms)),
    )
    running = asyncio.create_task(link.run(stop_event))
    await asyncio.sleep(0.3)

    assert (received, link.is_connected) == ([], False)
    stop_event.set()
    await asyncio.gather(serving, running)


async def test_quit_chosen_on_the_tray_stops_the_scheduler() -> None:
    server = AgentLinkServer(SchedulerAgentLinkSettings(token=_TOKEN, port=0, _env_file=None))
    scheduler_stop = asyncio.Event()
    serving = asyncio.create_task(server.run(scheduler_stop))
    await server.wait_listening()

    agent_stop = asyncio.Event()
    link = SchedulerLink(
        connector=WebSocketConnector(),
        settings=SchedulerAgentLinkSettings(token=_TOKEN, port=server.port, _env_file=None),
        on_alarms=lambda _alarms: None,
    )
    # 붙기 전에는 청할 곳이 없습니다.
    assert not await link.request_quit()
    running = asyncio.create_task(link.run(agent_stop))
    await _until(lambda: link.is_connected)

    # 트레이의 "종료"입니다. 작업 실행기가 종료 신호를 받은 것처럼 멈춥니다.
    assert await link.request_quit()
    async with asyncio.timeout(5):
        await serving
    assert scheduler_stop.is_set()

    agent_stop.set()
    await running
