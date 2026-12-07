"""
@file test_host_status.py
@description 호스트 에이전트의 트레이가 화면과 같은 상태를 보이도록 백엔드가 음성 상태와 화면 모드를 알리는지 확인합니다(HST-STAT-01).
@module backend.tests.test_host_status

테스트가 호스트 에이전트 노릇을 합니다. DB는 쓰지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest

from backend.app.services.display_service import DisplayService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_status_service import HostStatusService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_session_service import VoiceSessionService
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.display import ScreenMode
from shared.domain.voice import ListeningState, VoiceActivity, VoiceState
from shared.protocol.host_link import (
    CAPABILITY_DISPLAY,
    CAPABILITY_STATUS,
    KIND_DISPLAY_SET_MODE,
    KIND_LINK_PING,
    KIND_LINK_PONG,
    KIND_VOICE_LISTENING,
    KIND_VOICE_STATE,
    LinkPing,
    VoiceListening,
)


@dataclass
class _Services:
    """시험에 쓰는 서비스 묶음."""

    host: HostConnectionService
    voice: VoiceSessionService
    display: DisplayService
    status: HostStatusService


@pytest.fixture
async def services() -> AsyncIterator[_Services]:
    host = HostConnectionService(heartbeat_seconds=30.0)
    stream = StatusStreamService()
    voice = VoiceSessionService(host=host, stream=stream)
    display = DisplayService(host=host, stream=stream, initial_mode=ScreenMode.MINIMIZED)
    status = HostStatusService(host=host, voice=voice, display=display)
    yield _Services(host=host, voice=voice, display=display, status=status)
    await status.aclose()


async def _connect(
    services: _Services, capabilities: tuple[str, ...]
) -> tuple[FakeAgentLink, asyncio.Task[None]]:
    """시험용 호스트 에이전트를 붙이고 자기소개까지 마칩니다."""
    link = FakeAgentLink()
    serving = asyncio.create_task(services.host.serve(link))
    await link.hello(capabilities=capabilities)
    return link, serving


async def _disconnect(link: FakeAgentLink, serving: asyncio.Task[None]) -> None:
    link.disconnect()
    await serving


async def _listening(link: FakeAgentLink, state: ListeningState) -> None:
    await link.send(KIND_VOICE_LISTENING, VoiceListening(state=state))


async def test_a_new_agent_is_told_the_mode_and_the_voice_state(services: _Services) -> None:
    link, serving = await _connect(services, (CAPABILITY_STATUS, CAPABILITY_DISPLAY))

    # 붙으면 지금의 화면 모드와 음성 상태를 알려 줍니다.
    assert await link.expect(KIND_DISPLAY_SET_MODE) == {
        "mode": "minimized",
        "secondary": "panels",
        "is_automatic": False,
    }
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.UNAVAILABLE.value}

    # 듣기 상태를 알리면 화면에 보이는 상태가 그대로 돌아옵니다.
    await _listening(link, ListeningState.STANDBY)
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.IDLE.value}

    await _disconnect(link, serving)


async def test_states_only_the_backend_knows_reach_the_tray(services: _Services) -> None:
    link, serving = await _connect(services, (CAPABILITY_STATUS,))
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.UNAVAILABLE.value}
    await _listening(link, ListeningState.STANDBY)
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.IDLE.value}

    # 생각하는 중은 백엔드만 압니다. 시작과 끝을 모두 알립니다.
    with services.voice.activity(VoiceActivity.THINKING):
        assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.THINKING.value}
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.IDLE.value}

    await _disconnect(link, serving)


async def test_the_same_state_is_not_sent_twice(services: _Services) -> None:
    link, serving = await _connect(services, (CAPABILITY_STATUS,))
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.UNAVAILABLE.value}
    await _listening(link, ListeningState.STANDBY)
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.IDLE.value}

    # 같은 상태를 다시 알려 와도 보내지 않습니다. 다음에 오는 것은 ping의 답입니다.
    await _listening(link, ListeningState.STANDBY)
    await link.send(KIND_LINK_PING, LinkPing())
    await link.expect(KIND_LINK_PONG)
    await services.status.drain()

    await _disconnect(link, serving)


async def test_an_agent_without_a_tray_is_not_told(services: _Services) -> None:
    link, serving = await _connect(services, ())

    await _listening(link, ListeningState.STANDBY)
    await link.send(KIND_LINK_PING, LinkPing())
    await link.expect(KIND_LINK_PONG)
    await services.status.drain()

    await _disconnect(link, serving)


async def test_an_agent_that_comes_back_is_told_again(services: _Services) -> None:
    link, serving = await _connect(services, (CAPABILITY_STATUS, CAPABILITY_DISPLAY))
    assert await link.expect(KIND_DISPLAY_SET_MODE) == {
        "mode": "minimized",
        "secondary": "panels",
        "is_automatic": False,
    }
    assert await link.expect(KIND_VOICE_STATE) == {"state": VoiceState.UNAVAILABLE.value}
    await _disconnect(link, serving)

    # 그 사이에 화면에서 모드를 바꿨습니다.
    await services.display.set_mode(ScreenMode.MAXIMIZED)

    again, serving = await _connect(services, (CAPABILITY_STATUS, CAPABILITY_DISPLAY))
    assert await again.expect(KIND_DISPLAY_SET_MODE) == {
        "mode": "maximized",
        "secondary": "panels",
        "is_automatic": False,
    }
    assert await again.expect(KIND_VOICE_STATE) == {"state": VoiceState.UNAVAILABLE.value}
    await _disconnect(again, serving)
