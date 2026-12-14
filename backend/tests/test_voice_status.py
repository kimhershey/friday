"""
@file test_voice_status.py
@description 음성 상태와 화면 모드가 호스트 에이전트의 메시지에 따라 바뀌고 화면 쪽 API로 보이는지 검증합니다.
@module backend.tests.test_voice_status
"""

import asyncio
from contextlib import aclosing

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from backend.app.schemas.voice_status import (
    EVENT_DISPLAY,
    EVENT_LEVEL,
    EVENT_VOICE,
    DisplayStatus,
    LevelSample,
    VoiceStatus,
)
from backend.app.services.status_stream_service import StatusEvent, StatusStreamService
from backend.app.services.voice_session_service import VoiceSessionService
from shared.domain.display import ScreenMode
from shared.domain.voice import (
    LEVEL_BAND_COUNT,
    LevelSource,
    ListeningState,
    VoiceActivity,
    VoiceState,
)
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    CAPABILITY_DISPLAY,
    HOST_LINK_PATH,
    KIND_AUDIO_LEVELS,
    KIND_DISPLAY_MODE,
    KIND_DISPLAY_SET_MODE,
    KIND_HOST_HELLO,
    KIND_LINK_ERROR,
    KIND_LINK_PING,
    KIND_VOICE_LISTENING,
    AudioLevels,
    DisplayMode,
    HostHello,
    LinkPing,
    VoiceListening,
)

_BANDS = [10] * LEVEL_BAND_COUNT


def _hello(websocket: WebSocketTestSession, *, capabilities: list[str] | None = None) -> None:
    """자기소개를 보내고 환영 답을 받습니다."""
    hello = HostHello(agent_version="0.1.0", platform="win32", capabilities=capabilities or [])
    websocket.send_text(Envelope.wrap(KIND_HOST_HELLO, hello).encode())
    websocket.receive_text()


def _sync(websocket: WebSocketTestSession) -> None:
    """앞서 보낸 메시지가 모두 처리될 때까지 기다립니다(ping의 답은 차례대로 옵니다)."""
    websocket.send_text(Envelope.wrap(KIND_LINK_PING, LinkPing()).encode())
    websocket.receive_text()


def _listening(
    websocket: WebSocketTestSession,
    state: ListeningState,
    follow_up_seconds: float | None = None,
    *,
    wake_ready: bool = True,
) -> None:
    payload = VoiceListening(
        state=state, follow_up_seconds=follow_up_seconds, wake_ready=wake_ready
    )
    websocket.send_text(Envelope.wrap(KIND_VOICE_LISTENING, payload).encode())
    _sync(websocket)


def _voice(client: TestClient, web_headers: dict[str, str]) -> dict[str, object]:
    snapshot: dict[str, dict[str, object]] = client.get("/voice-status", headers=web_headers).json()
    return snapshot["voice"]


def test_status_requires_the_web_service_token(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    assert client.get("/voice-status").status_code == 401
    assert client.get("/voice-status", headers=agent_headers).status_code == 401
    assert client.get("/voice-status/stream").status_code == 401
    assert client.put("/display/mode", json={"mode": "minimized"}).status_code == 401


def test_voice_is_unavailable_until_the_host_agent_reports_listening(
    client: TestClient, agent_headers: dict[str, str], web_headers: dict[str, str]
) -> None:
    # 호스트 에이전트가 없으면 음성을 쓸 수 없습니다.
    assert _voice(client, web_headers) == {
        "state": "unavailable",
        "follow_up_seconds": None,
        "work": None,
        "wake_preparing": False,
    }

    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        # 붙기만 하고 듣기 상태를 알리지 않았으면 아직 쓸 수 없습니다.
        _hello(websocket)
        assert _voice(client, web_headers)["state"] == "unavailable"

        _listening(websocket, ListeningState.STANDBY)
        assert _voice(client, web_headers)["state"] == "idle"

        _listening(websocket, ListeningState.LISTENING)
        assert _voice(client, web_headers)["state"] == "listening"

        _listening(websocket, ListeningState.FOLLOW_UP, 8.0)
        assert _voice(client, web_headers) == {
            "state": "listening",
            "follow_up_seconds": 8.0,
            "work": None,
            "wake_preparing": False,
        }

        _listening(websocket, ListeningState.MUTED)
        assert _voice(client, web_headers) == {
            "state": "muted",
            "follow_up_seconds": None,
            "work": None,
            "wake_preparing": False,
        }

    # 연결이 사라지면 다시 쓸 수 없는 상태입니다.
    assert _voice(client, web_headers)["state"] == "unavailable"


def test_wake_preparing_is_shown_until_the_host_agent_is_ready(
    client: TestClient, agent_headers: dict[str, str], web_headers: dict[str, str]
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        _hello(websocket)
        # 처음 켰을 때 호출어 모델을 내려받고 읽는 동안은 준비 중으로 보입니다.
        _listening(websocket, ListeningState.STANDBY, wake_ready=False)
        assert _voice(client, web_headers)["wake_preparing"] is True

        _listening(websocket, ListeningState.STANDBY)
        assert _voice(client, web_headers)["wake_preparing"] is False

        _listening(websocket, ListeningState.STANDBY, wake_ready=False)

    # 연결이 사라지면 준비 중도 지웁니다(쓸 수 없는 상태로 보입니다).
    assert _voice(client, web_headers)["wake_preparing"] is False


def test_a_new_connection_forgets_the_previous_listening_state(
    client: TestClient, agent_headers: dict[str, str], web_headers: dict[str, str]
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as first:
        _hello(first)
        _listening(first, ListeningState.LISTENING)

        with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as second:
            _hello(second)
            assert _voice(client, web_headers)["state"] == "unavailable"


@pytest.mark.parametrize(
    "payload",
    [
        {"source": "microphone", "overall": 256, "bands": _BANDS},
        {"source": "microphone", "overall": 10, "bands": _BANDS[:-1]},
        {"source": "microphone", "overall": 10, "bands": [*_BANDS[:-1], -1]},
        {"source": "desk", "overall": 10, "bands": _BANDS},
    ],
)
def test_malformed_levels_are_reported_as_protocol_errors(
    client: TestClient, agent_headers: dict[str, str], payload: dict[str, object]
) -> None:
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        _hello(websocket)
        websocket.send_json({"kind": KIND_AUDIO_LEVELS, "payload": payload})

        reply = Envelope.decode(websocket.receive_text())

    assert reply.kind == KIND_LINK_ERROR


def test_screen_mode_is_changed_from_the_screen_and_from_the_host_agent(
    client: TestClient, agent_headers: dict[str, str], web_headers: dict[str, str]
) -> None:
    assert client.get("/voice-status", headers=web_headers).json()["display"] == {
        "mode": "maximized",
        "secondary_view": "panels",
    }

    # 표시 창을 다루지 않는 호스트 에이전트에는 모드를 알리지 않고 화면에만 반영합니다.
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        _hello(websocket)
        changed = client.put("/display/mode", json={"mode": "minimized"}, headers=web_headers)
        assert changed.json() == {"mode": "minimized", "secondary_view": "panels"}
        _sync(websocket)

    # 표시 창을 다루는 호스트 에이전트에는 창도 바꾸라고 알립니다.
    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        _hello(websocket, capabilities=[CAPABILITY_DISPLAY])
        # 붙으면 지금의 모드부터 알려 줍니다(HST-STAT-01).
        current = Envelope.decode(websocket.receive_text())
        assert current.kind == KIND_DISPLAY_SET_MODE
        assert DisplayMode.model_validate(current.payload).mode is ScreenMode.MINIMIZED

        client.put("/display/mode", json={"mode": "maximized"}, headers=web_headers)
        request = Envelope.decode(websocket.receive_text())
        assert request.kind == KIND_DISPLAY_SET_MODE
        assert DisplayMode.model_validate(request.payload).mode is ScreenMode.MAXIMIZED

        # 트레이 아이콘이나 말로 바꾼 모드는 호스트 에이전트가 알려 옵니다.
        reported = DisplayMode(mode=ScreenMode.MINIMIZED)
        websocket.send_text(Envelope.wrap(KIND_DISPLAY_MODE, reported).encode())
        _sync(websocket)

    snapshot = client.get("/voice-status", headers=web_headers).json()
    assert snapshot["display"] == {"mode": "minimized", "secondary_view": "panels"}


def test_unknown_screen_mode_is_rejected(client: TestClient, web_headers: dict[str, str]) -> None:
    response = client.put("/display/mode", json={"mode": "sideways"}, headers=web_headers)

    assert response.status_code == 422


async def _next_events(
    stream: StatusStreamService, count: int, *, heartbeat_seconds: float = 5.0
) -> list[StatusEvent | None]:
    """구독을 열어 사건을 정해진 수만큼 받습니다."""
    events: list[StatusEvent | None] = []
    async with aclosing(stream.subscribe(heartbeat_seconds=heartbeat_seconds)) as subscription:
        async for event in subscription:
            events.append(event)
            if len(events) == count:
                break
    return events


async def test_subscriber_first_receives_the_current_values() -> None:
    stream = StatusStreamService()
    stream.publish(EVENT_VOICE, VoiceStatus(state=VoiceState.IDLE), keep=True)
    stream.publish(EVENT_DISPLAY, DisplayStatus(mode=ScreenMode.MAXIMIZED), keep=True)
    # 측정값은 남기지 않으므로 나중에 붙은 구독자는 받지 않습니다.
    sample = LevelSample(source=LevelSource.MICROPHONE, overall=1, bands=_BANDS)
    stream.publish(EVENT_LEVEL, sample, keep=False)

    events = await _next_events(stream, 2)

    assert [event.name for event in events if event is not None] == [EVENT_VOICE, EVENT_DISPLAY]
    assert stream.subscriber_count == 0


async def test_slow_subscriber_receives_only_the_latest_value_of_each_event() -> None:
    stream = StatusStreamService()
    subscription = stream.subscribe(heartbeat_seconds=5.0)
    waiting = asyncio.ensure_future(anext(subscription))
    await asyncio.sleep(0)
    assert stream.subscriber_count == 1

    # 받는 쪽이 한 번 깨어나기 전에 측정값이 세 번, 상태가 한 번 옵니다.
    for overall in (1, 2, 3):
        sample = LevelSample(source=LevelSource.MICROPHONE, overall=overall, bands=_BANDS)
        stream.publish(EVENT_LEVEL, sample, keep=False)
    stream.publish(EVENT_VOICE, VoiceStatus(state=VoiceState.SPEAKING), keep=True)

    first = await waiting
    second = await anext(subscription)
    await subscription.aclose()

    assert first is not None and second is not None
    assert first.payload == LevelSample(source=LevelSource.MICROPHONE, overall=3, bands=_BANDS)
    assert second.payload == VoiceStatus(state=VoiceState.SPEAKING)
    assert stream.subscriber_count == 0


async def test_quiet_stream_sends_heartbeats() -> None:
    stream = StatusStreamService()

    events = await _next_events(stream, 1, heartbeat_seconds=0.01)

    assert events == [None]


async def test_closing_the_service_ends_every_subscription() -> None:
    stream = StatusStreamService()
    subscription = stream.subscribe(heartbeat_seconds=5.0)
    waiting = asyncio.ensure_future(anext(subscription, "ended"))
    await asyncio.sleep(0)

    stream.close()

    assert await asyncio.wait_for(waiting, 1.0) == "ended"
    assert stream.subscriber_count == 0
    # 닫힌 뒤에 여는 구독도 바로 끝납니다.
    assert [event async for event in stream.subscribe(heartbeat_seconds=5.0)] == []


def test_levels_reach_the_screen_only_in_the_matching_state(
    app: FastAPI, client: TestClient, agent_headers: dict[str, str]
) -> None:
    stream: StatusStreamService = app.state.status_stream_service
    voice: VoiceSessionService = app.state.voice_session_service
    received: list[tuple[str, object]] = []
    original_publish = stream.publish

    def record(name: str, payload: object, *, keep: bool) -> None:
        received.append((name, payload))
        original_publish(name, payload, keep=keep)  # type: ignore[arg-type]

    stream.publish = record  # type: ignore[method-assign]

    def send_levels(websocket: WebSocketTestSession, source: LevelSource, overall: int) -> None:
        levels = AudioLevels(source=source, overall=overall, bands=_BANDS)
        websocket.send_text(Envelope.wrap(KIND_AUDIO_LEVELS, levels).encode())
        _sync(websocket)

    with client.websocket_connect(HOST_LINK_PATH, headers=agent_headers) as websocket:
        _hello(websocket)

        # 듣는 중이 아닐 때의 마이크 소리는 화면으로 가지 않습니다(UI-09).
        _listening(websocket, ListeningState.STANDBY)
        send_levels(websocket, LevelSource.MICROPHONE, 11)

        # 듣는 중에는 마이크 소리만 갑니다.
        _listening(websocket, ListeningState.LISTENING)
        send_levels(websocket, LevelSource.MICROPHONE, 22)
        send_levels(websocket, LevelSource.SPEAKER, 33)

        # 말하는 중에는 스피커로 나가는 음성만 갑니다.
        with voice.activity(VoiceActivity.SPEAKING):
            send_levels(websocket, LevelSource.MICROPHONE, 44)
            send_levels(websocket, LevelSource.SPEAKER, 55)

    levels = [payload.overall for name, payload in received if name == EVENT_LEVEL]  # type: ignore[attr-defined]
    assert levels == [22, 55]


def test_activity_is_shown_before_the_listening_state(app: FastAPI) -> None:
    voice: VoiceSessionService = app.state.voice_session_service

    def state() -> VoiceState:
        return voice.status.state

    assert state() is VoiceState.UNAVAILABLE

    with voice.activity(VoiceActivity.THINKING):
        assert state() is VoiceState.THINKING
        # 겹치면 늦게 시작한 일을 보이고, 끝나면 앞의 일로 돌아갑니다.
        with voice.activity(VoiceActivity.SPEAKING):
            assert state() is VoiceState.SPEAKING
        assert state() is VoiceState.THINKING

    assert state() is VoiceState.UNAVAILABLE
