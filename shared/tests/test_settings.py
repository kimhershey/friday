"""
@file test_settings.py
@description 설정(CMN-CFG-01)의 검증 규칙을 확인합니다.
@module shared.tests.test_settings
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.config.settings import (
    BUILTIN_TTS_MODEL_FILES,
    AgentStatusSettings,
    AgentWakeSettings,
    BackendEndpointSettings,
    BackupSettings,
    DatabaseServerSettings,
    DatabaseSettings,
    GpuSettings,
    InferenceServerSettings,
    LoggingSettings,
    SpeechServerSettings,
    SttEngineSettings,
    TtsEngineSettings,
    WatchSettings,
    WebBackendLinkSettings,
    speech_gpu_reserve_mb,
)
from shared.domain.operating_mode import OperatingMode

_VALID_TOKEN = "t" * 43


def test_endpoint_defaults_to_loopback() -> None:
    settings = BackendEndpointSettings(_env_file=None)

    assert settings.host == "127.0.0.1"
    assert settings.http_base_url == "http://127.0.0.1:8000"
    assert settings.ws_base_url == "ws://127.0.0.1:8000"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.0.10", "example.com"])  # noqa: S104
def test_endpoint_rejects_non_loopback_host(host: str) -> None:
    with pytest.raises(ValidationError):
        BackendEndpointSettings(host=host, _env_file=None)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_endpoint_accepts_loopback_host(host: str) -> None:
    assert BackendEndpointSettings(host=host, _env_file=None).host == host


def test_endpoint_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRIDAY_BACKEND_PORT", "8123")

    assert BackendEndpointSettings(_env_file=None).port == 8123


def test_service_token_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FRIDAY_IF02_WEB_BACKEND_TOKEN", raising=False)

    with pytest.raises(ValidationError):
        WebBackendLinkSettings(_env_file=None)


def test_service_token_rejects_short_value() -> None:
    with pytest.raises(ValidationError):
        WebBackendLinkSettings(token="short", _env_file=None)


def test_service_token_is_not_shown_in_repr() -> None:
    settings = WebBackendLinkSettings(token=_VALID_TOKEN, _env_file=None)

    assert _VALID_TOKEN not in repr(settings)
    assert settings.token.get_secret_value() == _VALID_TOKEN


def test_database_url_keeps_password_out_of_text() -> None:
    settings = DatabaseSettings(password="p@ss/word-123", _env_file=None)

    assert "p@ss/word-123" not in str(settings.url)
    assert "p@ss/word-123" not in repr(settings)
    assert settings.url.password == "p@ss/word-123"
    assert settings.url.drivername == "postgresql+asyncpg"


def test_database_rejects_non_loopback_host() -> None:
    with pytest.raises(ValidationError):
        DatabaseSettings(host="10.0.0.5", password="x", _env_file=None)


def test_logging_level_is_normalized() -> None:
    assert LoggingSettings(level="debug", _env_file=None).level == "DEBUG"

    with pytest.raises(ValidationError):
        LoggingSettings(level="verbose", _env_file=None)


def test_watch_command_is_read_as_json_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRIDAY_WATCH_BACKEND_COMMAND", '["python", "-m", "backend.app"]')

    settings = WatchSettings(_env_file=None)

    assert settings.backend_command == ["python", "-m", "backend.app"]
    assert settings.web_command is None


def test_gpu_budget_leaves_room_for_the_speech_servers() -> None:
    settings = GpuSettings(
        total_memory_mb=32768, budget_normal_mb=28672, budget_yield_mb=9216, _env_file=None
    )

    # 자리의 모델이 쓸 수 있는 예산은 모드의 예산에서 음성 서버의 몫을 뺀 값입니다.
    assert settings.budget_for(OperatingMode.NORMAL, reserved_mb=3072) == 25600
    assert settings.budget_for(OperatingMode.YIELD, reserved_mb=3072) == 6144
    assert settings.budget_for(OperatingMode.NORMAL) == 28672
    # 최소 모드는 GPU에 아무것도 올리지 않습니다.
    assert settings.budget_for(OperatingMode.MINIMAL, reserved_mb=3072) == 0


def test_gpu_budget_does_not_go_below_zero_or_above_the_whole() -> None:
    small = GpuSettings(
        total_memory_mb=8192, budget_normal_mb=28672, budget_yield_mb=2048, _env_file=None
    )

    assert small.budget_for(OperatingMode.NORMAL, reserved_mb=3072) == 8192 - 3072
    assert small.budget_for(OperatingMode.YIELD, reserved_mb=3072) == 0


def test_the_yield_budget_never_exceeds_the_normal_budget() -> None:
    fitted = GpuSettings(
        total_memory_mb=8192, budget_normal_mb=5000, budget_yield_mb=9216, _env_file=None
    )

    # GPU를 양보하는 때라 일반 모드보다 더 쓸 수는 없습니다(뜰 때 일반 모드의 예산을 줄였을 때).
    assert fitted.budget_for(OperatingMode.YIELD) == 5000


def _cosyvoice_settings() -> TtsEngineSettings:
    return TtsEngineSettings(
        cosyvoice_python=Path("/opt/cosyvoice/bin/python"),
        cosyvoice_repo_dir=Path("/opt/cosyvoice/repo"),
        _env_file=None,
    )


def test_only_speech_servers_started_on_the_gpu_take_a_share() -> None:
    gpu = GpuSettings(stt_reserved_mb=3000, tts_reserved_mb=4000, _env_file=None)
    servers = SpeechServerSettings(_env_file=None)
    stt = SttEngineSettings(_env_file=None)
    no_tts = TtsEngineSettings(_env_file=None)

    # CosyVoice가 설정되지 않았으면 음성 합성 서버를 띄우지 않으므로 그 몫을 떼지 않습니다.
    assert speech_gpu_reserve_mb(gpu, servers, stt, no_tts) == 3000
    assert speech_gpu_reserve_mb(gpu, servers, stt, _cosyvoice_settings()) == 7000
    # CPU로 도는 음성 인식은 GPU 메모리를 쓰지 않습니다.
    on_cpu = SttEngineSettings(device="cpu", _env_file=None)
    assert speech_gpu_reserve_mb(gpu, servers, on_cpu, _cosyvoice_settings()) == 4000
    # 띄우지 않는 서버의 몫도 떼지 않습니다.
    off = SpeechServerSettings(stt_enabled=False, tts_enabled=False, _env_file=None)
    assert speech_gpu_reserve_mb(gpu, off, stt, _cosyvoice_settings()) == 0


def test_the_builtin_voice_takes_no_share_of_the_gpu(tmp_path: Path) -> None:
    gpu = GpuSettings(stt_reserved_mb=3000, tts_reserved_mb=4000, _env_file=None)
    servers = SpeechServerSettings(_env_file=None)
    stt = SttEngineSettings(_env_file=None)
    for name in BUILTIN_TTS_MODEL_FILES:
        (tmp_path / name).write_bytes(b"x")
    builtin = TtsEngineSettings(builtin_voice=True, builtin_model_dir=tmp_path, _env_file=None)

    # 내장 음성은 CPU로 돌아, 음성 합성 서버를 띄워도 GPU 메모리의 몫을 떼지 않습니다.
    assert builtin.uses_builtin_voice
    assert speech_gpu_reserve_mb(gpu, servers, stt, builtin) == 3000


def test_the_builtin_speaker_must_be_one_of_the_voices_in_the_model() -> None:
    assert TtsEngineSettings(_env_file=None).builtin_speaker == "F1"
    assert TtsEngineSettings(builtin_speaker="M2", _env_file=None).builtin_speaker == "M2"
    with pytest.raises(ValidationError):
        TtsEngineSettings(builtin_speaker="F9", _env_file=None)


def test_tts_is_configured_only_with_both_cosyvoice_locations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 비워 둔 환경변수는 적지 않은 것으로 봅니다.
    monkeypatch.setenv("FRIDAY_TTS_COSYVOICE_PYTHON", "")
    monkeypatch.setenv("FRIDAY_TTS_COSYVOICE_REPO_DIR", "C:/tools/CosyVoice")

    half = TtsEngineSettings(_env_file=None)
    monkeypatch.setenv("FRIDAY_TTS_COSYVOICE_PYTHON", "C:/tools/cosyvoice-env/python.exe")
    both = TtsEngineSettings(_env_file=None)

    assert half.cosyvoice_python is None
    assert not half.is_configured
    assert both.is_configured


def test_hotkeys_are_normalized_and_may_be_left_empty() -> None:
    status = AgentStatusSettings(hotkey_call=" Ctrl + Alt + F ", hotkey_screen_mode="")

    assert status.hotkey_call == "ctrl+alt+f"
    assert status.hotkey_screen_mode == ""
    assert status.hotkey_stop == "ctrl+alt+backspace"
    assert status.hotkey_panels == "ctrl+alt+p"


def test_the_panels_hotkey_cannot_share_a_key_with_another_action() -> None:
    with pytest.raises(ValidationError):
        AgentStatusSettings(hotkey_panels="ctrl+alt+h")


def test_hotkey_that_is_not_a_key_combination_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AgentStatusSettings(hotkey_mute="f")


def test_the_emergency_stop_key_cannot_be_left_empty() -> None:
    with pytest.raises(ValidationError):
        AgentStatusSettings(hotkey_stop="")


def test_one_key_cannot_do_two_things() -> None:
    with pytest.raises(ValidationError):
        AgentStatusSettings(hotkey_call="ctrl+alt+m")


def _bundle(tmp_path: Path, *programs: str) -> Path:
    """프로그램 몇 개가 놓인 런타임 폴더를 만듭니다."""
    runtime = tmp_path / "runtime"
    for program in programs:
        target = runtime / program
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", encoding="utf-8")
    return runtime


def test_bundled_programs_are_the_defaults_when_installed_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = _bundle(
        tmp_path, "llama/llama-server", "node/node", "pgsql/bin/pg_dump", "pgsql/bin/pg_restore"
    )
    monkeypatch.setenv("FRIDAY_RUNTIME_DIR", str(runtime))
    # .env에 빈 값으로 적혀 있어도 함께 설치된 것을 씁니다.
    monkeypatch.setenv("FRIDAY_ENGINE_LLAMA_SERVER_PATH", "")
    monkeypatch.setenv("FRIDAY_WATCH_NODE_PATH", " ")
    monkeypatch.setenv("FRIDAY_DB_SERVER_BIN_DIR", "")

    assert (
        InferenceServerSettings(_env_file=None).llama_server_path == runtime / "llama/llama-server"
    )
    assert WatchSettings(_env_file=None).node_path == runtime / "node/node"
    backup = BackupSettings(_env_file=None)
    assert backup.pg_dump_path == str(runtime / "pgsql/bin/pg_dump")
    assert backup.pg_restore_path == str(runtime / "pgsql/bin/pg_restore")
    server = DatabaseServerSettings(_env_file=None)
    assert server.bin_dir == runtime / "pgsql/bin"
    assert server.is_managed is True


def test_bundled_wake_model_is_found_by_the_model_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = _bundle(tmp_path, "wake-model/small/model.bin")
    monkeypatch.setenv("FRIDAY_RUNTIME_DIR", str(runtime))
    monkeypatch.delenv("FRIDAY_AGENT_WAKE_MODEL", raising=False)

    assert AgentWakeSettings(_env_file=None).bundled_model_dir == runtime / "wake-model/small"
    # 다른 이름의 모델은 담겨 있지 않으니 내려받습니다.
    assert AgentWakeSettings(_env_file=None, model="base").bundled_model_dir is None
    # 모델의 폴더를 직접 적으면 그 폴더를 씁니다.
    own = str(tmp_path / "own" / "small")
    assert AgentWakeSettings(_env_file=None, model=own).bundled_model_dir is None


def test_wake_model_folder_without_weights_is_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = _bundle(tmp_path, "wake-model/small/config.json")
    monkeypatch.setenv("FRIDAY_RUNTIME_DIR", str(runtime))
    monkeypatch.delenv("FRIDAY_AGENT_WAKE_MODEL", raising=False)

    assert AgentWakeSettings(_env_file=None).bundled_model_dir is None


def test_no_runtime_folder_means_no_bundled_wake_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FRIDAY_RUNTIME_DIR", raising=False)

    assert AgentWakeSettings(_env_file=None).bundled_model_dir is None


def test_configured_locations_win_over_bundled_programs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = _bundle(tmp_path, "llama/llama-server", "pgsql/bin/pg_dump")
    monkeypatch.setenv("FRIDAY_RUNTIME_DIR", str(runtime))
    own_server = tmp_path / "own" / "llama-server"
    own_dump = str(tmp_path / "own" / "pg_dump")

    engine = InferenceServerSettings(llama_server_path=own_server, _env_file=None)
    backup = BackupSettings(pg_dump_path=own_dump, _env_file=None)

    assert engine.llama_server_path == own_server
    assert backup.pg_dump_path == own_dump


def test_nothing_is_bundled_when_running_from_the_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FRIDAY_RUNTIME_DIR", raising=False)

    assert InferenceServerSettings(_env_file=None).llama_server_path is None
    assert WatchSettings(_env_file=None).node_path is None
    assert BackupSettings(_env_file=None).pg_dump_path == "pg_dump"
    assert DatabaseServerSettings(_env_file=None).is_managed is False
