"""
@file test_speech_servers.py
@description 음성 서버 관리자(SCH-GPU)가 운영 모드에 맞게 음성 인식 서버를 올리고 내리고 다시 띄우는지 확인합니다.
@module scheduler.tests.test_speech_servers

가짜 프로세스와 손으로 돌리는 시계로 확인합니다. DB는 쓰지 않습니다.
"""

import asyncio
import sys
from pathlib import Path

import pytest

from scheduler.gpu.manager import ServerState
from scheduler.gpu.speech_servers import SpeechServer, SpeechServerManager, build_speech_servers
from scheduler.tests.fakes import (
    FakeHealthChecker,
    FakeLauncher,
    ManualClock,
    RecordingUnitNotifier,
)
from scheduler.watch.restart_policy import RestartPolicy
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import (
    BUILTIN_TTS_MODEL_FILES,
    SpeechLinkSettings,
    SpeechServerSettings,
    SttEngineSettings,
    TtsEngineSettings,
)
from shared.domain.operating_mode import OperatingMode

_LOAD_TIMEOUT_SECONDS = 600.0


class _Rig:
    """관리자와 가짜 준비물을 한데 묶은 시험대."""

    def __init__(
        self,
        *,
        device: str = "auto",
        stt_enabled: bool = True,
        tts: TtsEngineSettings | None = None,
    ) -> None:
        self.mode = OperatingMode.NORMAL
        # 켜 두면 운영 모드를 읽지 못합니다(DB에 닿지 못하는 상황).
        self.mode_is_unreadable = False
        self.launcher = FakeLauncher()
        self.health = FakeHealthChecker()
        self.clock = ManualClock()
        self.notices = RecordingUnitNotifier()
        settings = SpeechServerSettings(
            stt_enabled=stt_enabled,
            load_timeout_seconds=_LOAD_TIMEOUT_SECONDS,
            reconcile_seconds=0.01,
            _env_file=None,
        )
        self.manager = SpeechServerManager(
            servers=build_speech_servers(
                settings,
                SpeechLinkSettings(_env_file=None),
                SttEngineSettings(device=device, _env_file=None),
                tts if tts is not None else TtsEngineSettings(_env_file=None),
            ),
            launcher=self.launcher,
            health_checker=self.health,
            mode_reader=self._read_mode,
            policy=RestartPolicy(
                min_delay_seconds=5,
                max_delay_seconds=60,
                max_failures=5,
                failure_window_seconds=300,
            ),
            settings=settings,
            stop_timeout_seconds=1,
            clock=self.clock,
            notifier=self.notices,
        )

    async def _read_mode(self) -> OperatingMode:
        if self.mode_is_unreadable:
            raise ConnectionError("시험용 오류")
        return self.mode


def _configured_tts() -> TtsEngineSettings:
    """CosyVoice의 위치가 적힌 음성 합성 설정."""
    return TtsEngineSettings(
        cosyvoice_python=Path("/opt/cosyvoice/bin/python"),
        cosyvoice_repo_dir=Path("/opt/cosyvoice/repo"),
        _env_file=None,
    )


def _declare(
    *,
    servers: SpeechServerSettings | None = None,
    link: SpeechLinkSettings | None = None,
    stt: SttEngineSettings | None = None,
    tts: TtsEngineSettings | None = None,
) -> tuple[SpeechServer, ...]:
    """적지 않은 설정은 기본값으로 두고 띄울 서버를 정합니다."""
    return build_speech_servers(
        servers if servers is not None else SpeechServerSettings(_env_file=None),
        link if link is not None else SpeechLinkSettings(_env_file=None),
        stt if stt is not None else SttEngineSettings(_env_file=None),
        tts if tts is not None else TtsEngineSettings(_env_file=None),
    )


def test_the_stt_server_is_declared_from_settings() -> None:
    link = SpeechLinkSettings(host="127.0.0.1", stt_port=8111, _env_file=None)

    (server,) = _declare(link=link)

    # 지금의 Python으로 모듈을 띄우고, 준비됐는지는 서버의 상태 경로로 봅니다.
    assert server.spec.unit_id == "EU-06"
    assert server.spec.command == (sys.executable, "-m", "engines.stt")
    assert server.spec.working_dir == PROJECT_ROOT
    assert server.spec.health_url == "http://127.0.0.1:8111/health"
    assert server.uses_gpu


def test_a_cpu_only_server_does_not_count_as_using_the_gpu() -> None:
    (server,) = _declare(stt=SttEngineSettings(device="CPU", _env_file=None))

    assert not server.uses_gpu


def test_the_tts_server_is_declared_only_when_cosyvoice_is_set_up(
    caplog: pytest.LogCaptureFixture,
) -> None:
    link = SpeechLinkSettings(host="127.0.0.1", tts_port=8112, _env_file=None)

    without = _declare(link=link)
    with_cosyvoice = _declare(link=link, tts=_configured_tts())

    # CosyVoice의 위치가 없으면 띄우지 않고, 까닭을 한 번 남깁니다.
    assert [server.spec.name for server in without] == ["stt"]
    assert "FRIDAY_TTS_COSYVOICE_PYTHON" in caplog.text
    tts = with_cosyvoice[1]
    assert tts.spec.unit_id == "EU-07"
    assert tts.spec.command == (sys.executable, "-m", "engines.tts")
    assert tts.spec.health_url == "http://127.0.0.1:8112/health"
    assert tts.uses_gpu


def test_without_cosyvoice_windows_speaks_with_its_own_voice_off_the_gpu(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")

    servers = _declare(tts=TtsEngineSettings(windows_voice=True, _env_file=None))

    # CosyVoice가 없어도 Windows 음성으로 말하도록 음성 합성 서버를 띄웁니다. GPU는 쓰지 않습니다.
    assert [server.spec.name for server in servers] == ["stt", "tts"]
    assert not servers[1].uses_gpu
    assert "Windows 음성" in caplog.text


def test_without_cosyvoice_the_builtin_voice_speaks_off_the_gpu(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Windows에서도 내장 음성의 모델이 있으면 Windows 음성보다 먼저 씁니다.
    monkeypatch.setattr(sys, "platform", "win32")
    for name in BUILTIN_TTS_MODEL_FILES:
        (tmp_path / name).write_bytes(b"x")
    tts = TtsEngineSettings(
        builtin_voice=True, builtin_model_dir=tmp_path, windows_voice=True, _env_file=None
    )

    servers = _declare(tts=tts)

    # 내장 음성은 CPU로 돌아 GPU를 쓰지 않으므로, 최소 모드에서도 내리지 않습니다.
    assert [server.spec.name for server in servers] == ["stt", "tts"]
    assert not servers[1].uses_gpu
    assert tts.uses_builtin_voice
    assert not tts.uses_windows_voice


def test_the_tts_server_can_be_turned_off() -> None:
    servers = _declare(
        servers=SpeechServerSettings(tts_enabled=False, _env_file=None), tts=_configured_tts()
    )

    assert [server.spec.name for server in servers] == ["stt"]


def test_nothing_is_declared_when_turned_off() -> None:
    servers = _declare(servers=SpeechServerSettings(stt_enabled=False, _env_file=None))

    assert servers == ()


async def test_the_server_is_started_and_becomes_ready() -> None:
    rig = _Rig()
    rig.health.unhealthy.add("stt")

    await rig.manager.reconcile()
    await rig.manager.reconcile()
    loading = rig.manager.states()
    rig.health.unhealthy.clear()
    await rig.manager.reconcile()

    # 한 번만 띄우고, 상태 경로가 답하면 준비된 것으로 봅니다.
    assert loading == {"stt": ServerState.LOADING}
    assert rig.manager.states() == {"stt": ServerState.READY}
    assert len(rig.launcher.specs_of("stt")) == 1


@pytest.mark.parametrize("mode", [OperatingMode.NORMAL, OperatingMode.YIELD])
async def test_the_server_stays_up_in_modes_that_use_the_gpu(mode: OperatingMode) -> None:
    rig = _Rig()
    rig.mode = mode

    await rig.manager.reconcile()

    assert rig.launcher.alive() == ["stt"]


async def test_a_gpu_server_is_taken_down_in_minimal_mode_and_comes_back() -> None:
    rig = _Rig()
    await rig.manager.reconcile()

    rig.mode = OperatingMode.MINIMAL
    await rig.manager.reconcile()
    in_minimal = rig.launcher.alive()
    rig.mode = OperatingMode.NORMAL
    await rig.manager.reconcile()

    # 최소 모드는 GPU에 아무것도 올리지 않습니다. 모드가 돌아오면 기다리지 않고 다시 띄웁니다.
    assert in_minimal == []
    assert rig.launcher.processes_of("stt")[0].terminated
    assert rig.launcher.alive() == ["stt"]


async def test_both_servers_are_kept_and_only_the_gpu_ones_leave_in_minimal_mode() -> None:
    rig = _Rig(device="cpu", tts=_configured_tts())

    await rig.manager.reconcile()
    in_normal = sorted(rig.launcher.alive())
    rig.mode = OperatingMode.MINIMAL
    await rig.manager.reconcile()

    # 음성 합성은 GPU에 올라가므로 내리고, CPU로 도는 음성 인식은 둡니다.
    assert in_normal == ["stt", "tts"]
    assert rig.launcher.alive() == ["stt"]


async def test_a_cpu_server_stays_up_in_minimal_mode() -> None:
    rig = _Rig(device="cpu")
    rig.mode = OperatingMode.MINIMAL

    await rig.manager.reconcile()

    assert rig.launcher.alive() == ["stt"]


async def test_a_server_that_ends_is_started_again_after_a_wait() -> None:
    rig = _Rig()
    await rig.manager.reconcile()

    # 모델을 올리지 못한 서버는 스스로 끝납니다.
    rig.launcher.processes_of("stt")[0].exit(3)
    await rig.manager.reconcile()
    right_after = len(rig.launcher.specs_of("stt"))
    rig.clock.advance(4)
    await rig.manager.reconcile()
    too_early = len(rig.launcher.specs_of("stt"))
    rig.clock.advance(2)
    await rig.manager.reconcile()

    assert right_after == 1
    assert too_early == 1
    assert len(rig.launcher.specs_of("stt")) == 2
    assert rig.manager.states() == {"stt": ServerState.LOADING}


async def test_loading_is_given_time_and_then_given_up() -> None:
    rig = _Rig()
    rig.health.unhealthy.add("stt")
    await rig.manager.reconcile()

    # 처음에는 모델을 내려받으므로 오래 기다려 줍니다.
    rig.clock.advance(_LOAD_TIMEOUT_SECONDS - 1)
    await rig.manager.reconcile()
    still_loading = rig.manager.states()
    rig.clock.advance(2)
    await rig.manager.reconcile()

    assert still_loading == {"stt": ServerState.LOADING}
    assert rig.manager.states() == {}
    assert rig.launcher.processes_of("stt")[0].terminated


async def test_a_ready_server_that_stops_answering_is_restarted() -> None:
    rig = _Rig()
    await rig.manager.reconcile()
    await rig.manager.reconcile()
    rig.health.unhealthy.add("stt")

    # 한두 번 답하지 않는 것은 넘어갑니다.
    await rig.manager.reconcile()
    await rig.manager.reconcile()
    after_two = rig.launcher.alive()
    await rig.manager.reconcile()

    assert after_two == ["stt"]
    assert rig.launcher.alive() == []


async def test_a_server_that_cannot_be_started_is_tried_again_later() -> None:
    rig = _Rig()
    rig.launcher.fail_to_start.add("stt")

    await rig.manager.reconcile()
    rig.launcher.fail_to_start.clear()
    await rig.manager.reconcile()
    too_early = rig.launcher.alive()
    rig.clock.advance(6)
    await rig.manager.reconcile()

    assert too_early == []
    assert rig.launcher.alive() == ["stt"]


async def test_a_server_that_keeps_failing_is_reported_to_the_user() -> None:
    rig = _Rig()
    rig.launcher.fail_to_start.add("stt")

    # 다섯 번째로 실패할 때 한 번 알립니다(PW-07).
    for _ in range(4):
        await rig.manager.reconcile()
        rig.clock.advance(61)
    before_the_fifth = list(rig.notices.notified)
    await rig.manager.reconcile()

    assert before_the_fifth == []
    assert rig.notices.notified == [("stt", 5)]


async def test_running_keeps_the_server_until_the_stop_signal() -> None:
    rig = _Rig()
    stop_event = asyncio.Event()

    task = asyncio.create_task(rig.manager.run(stop_event))
    async with asyncio.timeout(2):
        while rig.manager.states() != {"stt": ServerState.READY}:
            await asyncio.sleep(0.005)
    stop_event.set()
    await asyncio.wait_for(task, timeout=2)

    # 끝날 때 띄워 둔 서버를 내립니다.
    assert rig.launcher.alive() == []
    assert rig.manager.states() == {}


async def test_running_with_nothing_to_start_just_waits_for_the_stop_signal() -> None:
    rig = _Rig(stt_enabled=False)
    stop_event = asyncio.Event()

    task = asyncio.create_task(rig.manager.run(stop_event))
    await asyncio.sleep(0.03)
    still_running = not task.done()
    stop_event.set()
    await asyncio.wait_for(task, timeout=2)

    assert still_running
    assert rig.manager.names == ()
    assert rig.launcher.started == []


async def test_a_failure_to_read_the_mode_leaves_the_server_as_it_is() -> None:
    rig = _Rig()
    stop_event = asyncio.Event()
    task = asyncio.create_task(rig.manager.run(stop_event))
    async with asyncio.timeout(2):
        while rig.manager.states() != {"stt": ServerState.READY}:
            await asyncio.sleep(0.005)

    # DB에 잠깐 닿지 못해도 서버를 내리지 않고 다음에 다시 봅니다.
    rig.mode_is_unreadable = True
    await asyncio.sleep(0.05)
    during = rig.launcher.alive()
    stop_event.set()
    await asyncio.wait_for(task, timeout=2)

    assert during == ["stt"]
