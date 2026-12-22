"""
@file test_voice_output.py
@description 프라이데이가 말하는 속도와 음량(VR-14)의 설정 API, 한 단계씩 옮기는 도구, 소리에 곱하는 크기, 조용한 시간의 낮춘 음량(VR-16)을 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_voice_output
"""

import struct
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.quiet_hours import QuietHoursBody
from backend.app.schemas.voice_output import (
    SPEED_LEVELS,
    VOLUME_LEVELS,
    StyleStep,
    VoiceOutputBody,
    step_level,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.pcm_gain import scale_pcm16
from backend.app.services.quiet_hours_service import QuietHoursService
from backend.app.services.speech_service import SpeechService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_output_service import SpeechStyle, VoiceOutputService
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.speech_tools import SetSpeechStyleTool
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.voice_fakes import SAMPLE_VALUE, FakeSynthesizer
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.settings import SettingRow
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/settings/voice-output"
_QUIET_RATIO = 0.5
_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.VOICE,
    now=datetime(2026, 12, 6, 9, 0, tzinfo=UTC),
)


_DEFAULTS = {"speed": 1.0, "volume": 1.0, "reads_typed_answers": False}


def _samples(audio: bytes) -> list[int]:
    """16비트 소리를 표본의 목록으로 읽습니다."""
    return [value for (value,) in struct.iter_unpack("<h", audio)]


def _pcm(*values: int) -> bytes:
    """표본의 목록을 16비트 소리로 적습니다."""
    return struct.pack(f"<{len(values)}h", *values)


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(
            delete(SettingRow).where(
                SettingRow.key.like("voice_output.%") | SettingRow.key.like("quiet_hours.%")
            )
        )


@pytest.fixture(autouse=True)
async def clean_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    await _clear(db_engine)
    yield
    await _clear(db_engine)


class _Clock:
    """서울의 시각으로 맞추는 시계. 처음은 낮입니다."""

    def __init__(self) -> None:
        self.set_seoul(14)

    def set_seoul(self, hour: int) -> None:
        self.now = datetime(2026, 12, 6, hour, 0, tzinfo=ZoneInfo("Asia/Seoul")).astimezone(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def quiet(db_engine: AsyncEngine, clock: _Clock) -> QuietHoursService:
    return QuietHoursService(
        session_factory=create_session_factory(db_engine), timezone="Asia/Seoul", now=clock
    )


@pytest.fixture
def service(db_engine: AsyncEngine, quiet: QuietHoursService) -> VoiceOutputService:
    return VoiceOutputService(
        session_factory=create_session_factory(db_engine),
        quiet=quiet,
        quiet_volume_ratio=_QUIET_RATIO,
    )


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


# ── 소리의 크기 ────────────────────────────────────────────


def test_a_gain_of_one_leaves_the_audio_as_it_is() -> None:
    audio = _pcm(100, -200, 300)

    assert scale_pcm16(audio, 1.0) is audio
    assert scale_pcm16(b"", 0.5) == b""


def test_the_gain_multiplies_every_sample() -> None:
    assert _samples(scale_pcm16(_pcm(1000, -1000, 0, 3), 0.5)) == [500, -500, 0, 2]
    assert _samples(scale_pcm16(_pcm(1000, -1000), 1.4)) == [1400, -1400]


def test_samples_that_would_overflow_stop_at_the_ends() -> None:
    assert _samples(scale_pcm16(_pcm(30000, -30000), 1.4)) == [32767, -32768]


def test_a_stray_last_byte_is_kept() -> None:
    scaled = scale_pcm16(_pcm(1000) + b"\x07", 0.5)

    assert scaled == _pcm(500) + b"\x07"


# ── 단계 ─────────────────────────────────────────────────


def test_a_step_moves_one_level_and_stops_at_the_ends() -> None:
    assert step_level(1.0, StyleStep.DOWN, SPEED_LEVELS, 1.0) == 0.85
    assert step_level(1.0, StyleStep.UP, SPEED_LEVELS, 1.0) == 1.15
    assert step_level(SPEED_LEVELS[0], StyleStep.DOWN, SPEED_LEVELS, 1.0) == SPEED_LEVELS[0]
    assert step_level(SPEED_LEVELS[-1], StyleStep.UP, SPEED_LEVELS, 1.0) == SPEED_LEVELS[-1]
    assert step_level(1.5, StyleStep.RESET, SPEED_LEVELS, 1.0) == 1.0
    # 단계 밖의 값은 가장 가까운 단계에서 옮깁니다.
    assert step_level(0.9, StyleStep.UP, SPEED_LEVELS, 1.0) == 1.0


# ── 서비스 ────────────────────────────────────────────────


async def test_it_speaks_normally_until_something_is_chosen(service: VoiceOutputService) -> None:
    assert await service.load() is True

    assert service.view().model_dump() == _DEFAULTS
    assert service.style() == SpeechStyle(speed=1.0, gain=1.0)


async def test_a_change_is_kept_and_read_back_by_a_new_service(
    service: VoiceOutputService, db_engine: AsyncEngine, quiet: QuietHoursService
) -> None:
    await service.update_settings(VoiceOutputBody(speed=0.85))
    await service.update_settings(VoiceOutputBody(volume=1.2))

    restarted = VoiceOutputService(
        session_factory=create_session_factory(db_engine),
        quiet=quiet,
        quiet_volume_ratio=_QUIET_RATIO,
    )
    await restarted.load()

    assert restarted.style() == SpeechStyle(speed=0.85, gain=1.2)


async def test_steps_move_one_level_and_stay_at_the_ends(service: VoiceOutputService) -> None:
    slower = await service.step(speed=StyleStep.DOWN)
    louder = await service.step(volume=StyleStep.UP)
    assert (slower.speed, louder.volume) == (0.85, 1.2)

    # 끝까지 올린 뒤에는 더 올라가지 않습니다.
    for _ in VOLUME_LEVELS:
        await service.step(volume=StyleStep.UP)
    assert service.view().volume == VOLUME_LEVELS[-1]

    # 한쪽만 되돌리면 다른 쪽은 그대로입니다.
    restored = await service.step(volume=StyleStep.RESET)
    assert (restored.speed, restored.volume) == (0.85, 1.0)


async def test_a_stored_value_of_the_wrong_shape_falls_back(
    service: VoiceOutputService, db_engine: AsyncEngine
) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        repository = SettingsRepository(session)
        await repository.set("voice_output.speed", "fast")
        await repository.set("voice_output.volume", 0.55)

    view = await service.get_settings()

    # 글자는 처음 값으로, 단계 밖의 수는 가장 가까운 단계로 읽습니다.
    assert (view.speed, view.volume) == (1.0, 0.6)


async def test_quiet_hours_lower_the_volume_but_not_the_setting(
    service: VoiceOutputService, quiet: QuietHoursService, clock: _Clock
) -> None:
    await quiet.update_settings(QuietHoursBody(is_enabled=True))
    await service.update_settings(VoiceOutputBody(volume=0.8))

    # 낮에는 고른 음량 그대로 말합니다.
    assert service.style().gain == pytest.approx(0.8)

    # 조용한 시간에는 낮춘 음량으로 말하고(VR-16), 설정은 그대로 남습니다.
    clock.set_seoul(2)
    assert service.style().gain == pytest.approx(0.8 * _QUIET_RATIO)
    assert service.view().volume == 0.8


# ── 말하기에 닿는지 ─────────────────────────────────────────


async def test_each_sentence_is_made_with_the_speed_and_volume_of_that_moment(
    service: VoiceOutputService,
) -> None:
    synthesizer = FakeSynthesizer()
    host = HostConnectionService(heartbeat_seconds=30)
    stream = StatusStreamService()
    speech_service = SpeechService(
        host=host,
        voice=None,  # type: ignore[arg-type]  # 합성만 보므로 음성 세션은 쓰지 않습니다.
        stream=stream,
        synthesizer=synthesizer,
        playback_margin_seconds=0,
        style=service.style,
    )

    first = await speech_service.synthesize("첫 문장입니다.")
    await service.update_settings(VoiceOutputBody(speed=1.3, volume=0.6))
    second = await speech_service.synthesize("둘째 문장입니다.")

    assert first is not None
    assert second is not None
    assert synthesizer.speeds == [1.0, 1.3]
    assert set(_samples(first.audio)) == {SAMPLE_VALUE}
    assert set(_samples(second.audio)) == {round(SAMPLE_VALUE * 0.6)}
    # 속도는 합성 서버가 맞추므로 백엔드는 소리의 길이를 바꾸지 않습니다.
    assert len(second.audio) == len("둘째 문장입니다.") * (
        len(first.audio) // len("첫 문장입니다.")
    )


@pytest.mark.parametrize(("logs_text", "is_written"), [(False, False), (True, True)])
async def test_a_spoken_sentence_is_logged_with_its_text_only_while_debugging(
    logs_text: bool, is_written: bool, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="backend.app.services.speech_service")
    speech_service = SpeechService(
        host=HostConnectionService(heartbeat_seconds=30),
        voice=None,  # type: ignore[arg-type]  # 합성만 보므로 음성 세션은 쓰지 않습니다.
        stream=StatusStreamService(),
        synthesizer=FakeSynthesizer(),
        playback_margin_seconds=0,
        logs_text=logs_text,
    )

    await speech_service.synthesize("메모장을 열었습니다.")

    # 평소에는 글자 수와 시간만 남기고, 살피는 설정을 켠 동안만 문장을 남깁니다.
    assert "말할 문장을 만들었습니다 (11자" in caplog.text
    assert ("메모장을 열었습니다." in caplog.text) is is_written


# ── 설정 API ──────────────────────────────────────────────


async def test_the_settings_are_read_and_changed_one_field_at_a_time(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    assert (await client.get(_PATH)).json() == _DEFAULTS

    changed = await client.put(_PATH, json={"speed": 1.15})
    assert changed.status_code == 200
    assert changed.json() == {**_DEFAULTS, "speed": 1.15}

    changed = await client.put(_PATH, json={"volume": 0.4})
    assert changed.json() == {**_DEFAULTS, "speed": 1.15, "volume": 0.4}

    # 글로 물은 답도 읽을지는 처음에는 꺼져 있고, 켜도 다른 값은 그대로입니다(VR-20).
    changed = await client.put(_PATH, json={"reads_typed_answers": True})
    assert changed.json() == {"speed": 1.15, "volume": 0.4, "reads_typed_answers": True}
    assert app.state.voice_output_service.reads_typed_answers is True

    # 바꾼 값은 곧바로 말하기가 읽는 값이 됩니다.
    style = app.state.voice_output_service.style()
    assert (style.speed, style.gain) == (1.15, pytest.approx(0.4))


@pytest.mark.parametrize(
    "body",
    [
        {"speed": 1.1},
        {"volume": 2.0},
        {"speed": "fast"},
        {"loudness": 1.0},
        {"reads_typed_answers": "sometimes"},
        {"reads_typed_answers": "yes"},
        {"reads_typed_answers": 1},
    ],
)
async def test_values_outside_the_levels_are_refused(
    client: httpx.AsyncClient, body: dict[str, object]
) -> None:
    response = await client.put(_PATH, json=body)

    assert response.status_code == 422
    assert (await client.get(_PATH)).json() == _DEFAULTS


async def test_the_settings_need_the_web_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get(_PATH)).status_code == 401
        assert (await anonymous.put(_PATH, json={"speed": 1.3})).status_code == 401


# ── 도구 ─────────────────────────────────────────────────


def test_the_tool_is_a_light_change_done_by_the_backend(service: VoiceOutputService) -> None:
    spec = SetSpeechStyleTool(voice_output=service).spec

    assert (spec.name, spec.base_grade, spec.location, spec.group) == (
        "set_speech_style",
        PermissionGrade.LIGHT,
        ExecutionLocation.BACKEND,
        ToolGroup.DISPLAY,
    )
    assert spec.unattended_allowed is False


async def test_the_tool_says_what_it_is_about_to_change(service: VoiceOutputService) -> None:
    tool = SetSpeechStyleTool(voice_output=service)

    summary = await tool.summarize({"speed": "slower", "volume": "louder"})

    assert summary.target == "속도 느리게, 음량 크게"


async def test_slower_and_louder_move_one_level_and_say_so(service: VoiceOutputService) -> None:
    tool = SetSpeechStyleTool(voice_output=service)

    slower = await tool.run({"speed": "slower"}, _CONTEXT)
    louder = await tool.run({"volume": "louder"}, _CONTEXT)

    assert slower.text == "말하는 속도를 0.85배로 맞췄습니다. 지금부터 그렇게 말합니다."
    assert louder.text == "말하는 음량을 120퍼센트로 맞췄습니다. 지금부터 그렇게 말합니다."
    assert service.style() == SpeechStyle(speed=0.85, gain=1.2)


async def test_the_tool_tells_when_it_is_already_at_the_end(service: VoiceOutputService) -> None:
    tool = SetSpeechStyleTool(voice_output=service)
    await service.update_settings(VoiceOutputBody(speed=SPEED_LEVELS[-1]))

    output = await tool.run({"speed": "faster"}, _CONTEXT)

    assert output.text == "말하는 속도는 이미 가장 빠르게 맞춰져 있습니다."
    assert output.is_error is False
    assert service.view().speed == SPEED_LEVELS[-1]


async def test_normal_puts_both_back(service: VoiceOutputService) -> None:
    tool = SetSpeechStyleTool(voice_output=service)
    await service.update_settings(VoiceOutputBody(speed=1.5, volume=0.4))

    output = await tool.run({"speed": "normal", "volume": "normal"}, _CONTEXT)

    assert output.text == (
        "말하는 속도를 1배로 맞췄습니다. 말하는 음량을 100퍼센트로 맞췄습니다. "
        "지금부터 그렇게 말합니다."
    )
    assert service.view().model_dump() == _DEFAULTS


async def test_the_tool_needs_something_to_change(service: VoiceOutputService) -> None:
    tool = SetSpeechStyleTool(voice_output=service)

    with pytest.raises(ToolError):
        await tool.run({}, _CONTEXT)
