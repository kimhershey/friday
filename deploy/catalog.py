"""
@file catalog.py
@description 설치(DEP-INST) — 설치 단계의 목록입니다. 점검 단계와 고를 수 있는 설치 항목을 한곳에서 관리합니다(PRE-14).
@module deploy.catalog

설치(`python -m deploy install`)와 설치 뒤 점검(`python -m deploy check`)이 같은 목록을 씁니다.
단계를 더할 때는 `build_steps`의 목록에 한 줄을 더합니다. 2단계의 카메라 점검(DEP-INST-04)도 그렇게 더합니다.

설치 파일로 설치한 프라이데이는 실행 파일이 뜰 때마다 `build_runtime_steps`의 짧은 목록을 돌립니다
(`python -m deploy prepare`). 준비물이 함께 설치되어 있으므로 설정 파일, 내장 DB, 테이블, 저장 폴더만 맞춥니다.
"""

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from deploy.postgres_admin import DatabaseAdmin
from deploy.step import InstallStep
from deploy.steps.database import DatabaseStep
from deploy.steps.database_server import DatabaseServerStep, choose_database_port
from deploy.steps.env_setup import EnvFileStep
from deploy.steps.speech_models import SpeechModelNeed, SpeechModelsStep
from deploy.steps.storage import StorageStep
from deploy.steps.tools import ChromeStep, InferenceServerStep, RequiredToolsStep
from deploy.steps.voice_model import VoiceModelStep
from deploy.steps.web_build import WebBuildStep
from deploy.steps.windows_setup import AutostartStep, WakeTimerStep
from deploy.tts_model import BuiltinVoiceModelStore, DownloadedVoiceModelStore
from deploy.whisper_models import FasterWhisperModelStore, SpeechModelStore
from shared.config.paths import DATA_ROOT
from shared.config.settings import (
    AgentWakeSettings,
    BackupSettings,
    BrowserSettings,
    DatabaseServerSettings,
    DatabaseSettings,
    InferenceServerSettings,
    LoggingSettings,
    StorageSettings,
    SttEngineSettings,
    TtsEngineSettings,
)
from shared.db.migrate import script_heads, upgrade_all
from shared.system.commands import CommandRunner
from shared.system.postgres_server import PostgresServer, ServerCommandRunner, build_postgres_server
from shared.system.power_config import WindowsPowerConfig
from shared.system.task_scheduler import WindowsTaskScheduler, build_friday_logon_task

# 설치하면서 내려받은 묶음을 두는 폴더(데이터 폴더 기준).
_DOWNLOAD_CACHE = Path("var/downloads")


@dataclass(frozen=True)
class InstallOptions:
    """
    설치할 때 사용자가 정하는 것.

    @param project_root: 저장소 루트
    @param admin_user: PostgreSQL 관리자 계정의 이름
    @param reset_db_password: DB 계정이 이미 있을 때 암호를 `.env`의 값으로 바꿔도 되는지
    @param ask_admin_password: PostgreSQL 관리자 계정의 암호를 받아 오는 함수
    @param say: 오래 걸리는 단계가 시작할 때 한 줄을 보이는 함수
    """

    project_root: Path
    admin_user: str
    reset_db_password: bool
    ask_admin_password: Callable[[str], str | None]
    say: Callable[[str], None] = lambda _message: None


def load_speech_model_needs() -> list[SpeechModelNeed]:
    """
    `.env`에서 미리 받아 둘 음성 모델을 읽습니다.

    @returns: 호출어를 가리는 모델과 음성 인식 서버의 모델
    """
    wake = AgentWakeSettings()
    stt = SttEngineSettings()
    return [
        SpeechModelNeed(
            label="호출어",
            model=wake.model,
            cache_dir=wake.resolved_model_cache_dir,
            setting="FRIDAY_AGENT_WAKE_MODEL",
        ),
        SpeechModelNeed(
            label="음성 인식",
            model=stt.model,
            cache_dir=stt.resolved_model_cache_dir,
            setting="FRIDAY_STT_MODEL",
        ),
    ]


def build_steps(
    options: InstallOptions,
    *,
    runner: CommandRunner,
    admin: DatabaseAdmin,
    speech_models: SpeechModelStore | None = None,
    voice_model: BuiltinVoiceModelStore | None = None,
) -> list[InstallStep]:
    """
    설치 단계를 하는 순서대로 만듭니다.

    `.env`는 앞 단계가 만들 수 있으므로, 설정은 단계가 돌 때 읽습니다.

    @param options: 사용자가 정한 것
    @param runner: 바깥 프로그램을 부르는 실행기
    @param admin: PostgreSQL에 일을 시키는 어댑터
    @param speech_models: 음성 모델을 찾고 내려받는 어댑터. 주지 않으면 faster-whisper의 것을 씁니다.
    @param voice_model: 내장 음성의 모델을 받아 두는 어댑터. 주지 않으면 인터넷에서 받습니다.
    @returns: 설치 단계의 목록
    """
    root = options.project_root
    environment = dict(os.environ)
    is_windows = sys.platform == "win32"

    def _dump_programs() -> list[str]:
        backup = BackupSettings()
        return [backup.pg_dump_path, backup.pg_restore_path]

    return [
        # 꼭 있어야 하는 단계
        RequiredToolsStep(runner=runner, dump_programs=_dump_programs),
        EnvFileStep(env_path=DATA_ROOT / ".env", example_path=root / ".env.example"),
        WebBuildStep(runner=runner, web_dir=root / "web"),
        DatabaseStep(
            admin=admin,
            load_account=DatabaseSettings,
            migrate=lambda account: upgrade_all(account.url),
            script_heads=script_heads,
            admin_user=options.admin_user,
            ask_admin_password=options.ask_admin_password,
            reset_password=options.reset_db_password,
        ),
        StorageStep(load_root=lambda: StorageSettings().resolved_root),
        # 고를 수 있는 항목
        ChromeStep(
            runner=runner,
            configured_path=lambda: BrowserSettings().chrome_path,
            environment=environment,
        ),
        InferenceServerStep(configured_path=lambda: InferenceServerSettings().llama_server_path),
        SpeechModelsStep(
            store=speech_models or FasterWhisperModelStore(),
            load_needs=load_speech_model_needs,
            say=options.say,
        ),
        VoiceModelStep(
            store=voice_model or DownloadedVoiceModelStore(DATA_ROOT / _DOWNLOAD_CACHE),
            load_settings=TtsEngineSettings,
            say=options.say,
        ),
        AutostartStep(
            scheduler=WindowsTaskScheduler(runner),
            task=build_friday_logon_task(root, environment),
            is_windows=is_windows,
        ),
        WakeTimerStep(power=WindowsPowerConfig(runner), is_windows=is_windows),
    ]


_PRODUCTION = "production"


def _first_runtime_values() -> dict[str, str]:
    """
    설치 파일로 설치한 프라이데이의 `.env`를 처음 만들 때, 예시의 값 대신 적을 값.

    @returns: 변수 이름과 값. 실행 환경은 운영으로, DB 포트는 비어 있는 포트로 둡니다.
    """
    return {
        "FRIDAY_ENV": _PRODUCTION,
        "FRIDAY_DB_PORT": str(choose_database_port()),
    }


def load_database_server(runner: ServerCommandRunner) -> PostgresServer | None:
    """
    `.env`를 읽어 내장 DB의 어댑터를 만듭니다.

    @param runner: 바깥 프로그램을 부르는 실행기
    @returns: 어댑터. 프라이데이가 DB를 직접 띄우지 않는 설치면 None
    """
    return build_postgres_server(
        server=DatabaseServerSettings(),
        database=DatabaseSettings(),
        logging=LoggingSettings(),
        runner=runner,
    )


def build_runtime_steps(
    options: InstallOptions,
    *,
    runner: ServerCommandRunner,
    admin: DatabaseAdmin,
) -> list[InstallStep]:
    """
    설치 파일로 설치한 프라이데이가 뜨기 전에 맞추는 단계를 하는 순서대로 만듭니다.

    Python, Node.js, PostgreSQL, llama-server와 웹 화면의 빌드는 함께 설치되어 있으므로 확인하지 않습니다.

    @param options: 사용자가 정한 것
    @param runner: 바깥 프로그램을 부르는 실행기
    @param admin: PostgreSQL에 일을 시키는 어댑터
    @returns: 준비 단계의 목록
    """
    root = options.project_root
    return [
        EnvFileStep(
            env_path=DATA_ROOT / ".env",
            example_path=root / ".env.example",
            first_values=_first_runtime_values,
        ),
        DatabaseServerStep(
            load_server=lambda: load_database_server(runner),
            load_account=DatabaseSettings,
            admin=admin,
        ),
        DatabaseStep(
            admin=admin,
            load_account=DatabaseSettings,
            migrate=lambda account: upgrade_all(account.url),
            script_heads=script_heads,
            admin_user=options.admin_user,
            ask_admin_password=options.ask_admin_password,
            reset_password=options.reset_db_password,
        ),
        StorageStep(load_root=lambda: StorageSettings().resolved_root),
    ]
