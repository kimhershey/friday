"""
@file settings.py
@description 설정(CMN-CFG-01) — 환경변수를 기능별·연결별 묶음으로 읽고 검증합니다.
@module shared.config.settings

묶음을 나눈 이유(PRE-06):
- 실행 단위마다 자기에게 필요한 묶음만 읽습니다. 호스트 에이전트는 DB 묶음을 읽지 않습니다.
- 연결(IF-번호)마다 토큰을 따로 두어, 연결이 늘어도 묶음 하나만 더하면 됩니다.
"""

import ipaddress
import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from shared.config.paths import (
    DATA_ROOT,
    bundled_directory,
    bundled_program,
    prefer_bundled_program,
    resolve_project_path,
)
from shared.domain.display import MarkMonitor
from shared.domain.hotkey import parse_key_combo
from shared.domain.listening import WakeMatch
from shared.domain.operating_mode import OperatingMode

# 서비스 토큰의 최소 길이. secrets.token_urlsafe(32)의 결과(43자)를 받도록 잡았습니다.
MIN_SERVICE_TOKEN_LENGTH = 32

ServiceToken = Annotated[SecretStr, Field(min_length=MIN_SERVICE_TOKEN_LENGTH)]
PortNumber = Annotated[int, Field(ge=1, le=65535)]

# 화면 토큰을 주고받는 환경변수. 작업 실행기가 이 이름으로 자식 프로세스에 줍니다.
SCREEN_ACCESS_ENV_PREFIX = "FRIDAY_SCREEN_ACCESS_"
SCREEN_MAIN_TOKEN_VARIABLE = f"{SCREEN_ACCESS_ENV_PREFIX}MAIN_TOKEN"
SCREEN_OVERLAY_TOKEN_VARIABLE = f"{SCREEN_ACCESS_ENV_PREFIX}OVERLAY_TOKEN"


class Environment(StrEnum):
    """실행 환경 구분."""

    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TEST = "test"


class Locale(StrEnum):
    """표시 언어. 기본은 한국어입니다(UI-08)."""

    KO = "ko"
    EN = "en"


def ensure_loopback_host(host: str) -> str:
    """
    주소가 이 PC 안(루프백)만 가리키는지 확인합니다(NF-08).

    @param host: 환경변수에서 읽은 호스트 이름 또는 IP
    @returns: 검증을 통과한 호스트
    @raises ValueError: 루프백이 아닌 주소일 때
    """
    if host == "localhost":
        return host

    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise ValueError("호스트는 localhost 또는 루프백 IP여야 합니다") from error

    if not address.is_loopback:
        raise ValueError("프라이데이의 포트는 이 PC 안(루프백)에만 열 수 있습니다")
    return host


# 함께 설치된 런타임 폴더 안에서 프로그램이 놓이는 곳. 설치 파일을 만드는 쪽(deploy.package)과 같은 값입니다.
_BUNDLED_POSTGRES = "pgsql/bin"
_BUNDLED_LLAMA = "llama"
_BUNDLED_NODE = "node"
_LLAMA_SERVER_PROGRAM = "llama-server"
# 함께 설치된 호출어 모델: 런타임 폴더의 wake-model 아래, 모델의 이름으로 된 폴더에 놓입니다.
_BUNDLED_WAKE_MODEL = "wake-model"
_WAKE_MODEL_WEIGHTS = "model.bin"
# 함께 설치된 음성 합성 모델(Supertonic 3): 런타임 폴더의 tts-model 아래에 놓입니다.
_BUNDLED_TTS_MODEL = "tts-model/supertonic-3"
_NODE_PROGRAM = "node"


class FridaySettings(BaseSettings):
    """모든 설정 묶음의 공통 기반. 데이터 폴더(따로 정하지 않았으면 저장소 루트)의 .env와 프로세스 환경변수를 읽습니다."""

    model_config = SettingsConfigDict(
        env_file=DATA_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )


class AppSettings(FridaySettings):
    """실행 환경과 표시 언어."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_")

    env: Environment = Environment.DEVELOPMENT
    locale: Locale = Locale.KO
    timezone: str = "Asia/Seoul"

    @field_validator("timezone")
    @classmethod
    def _timezone_exists(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"알 수 없는 시간대입니다: {value}") from error
        return value


class LoggingSettings(FridaySettings):
    """로그 수준과 로그 파일 위치(CMN-LOG)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_LOG_")

    level: str = "INFO"
    dir: Path = Path("var/logs")
    max_bytes: Annotated[int, Field(ge=1024)] = 10 * 1024 * 1024
    backup_count: Annotated[int, Field(ge=0)] = 5
    # 음성을 살필 때만 켭니다. 켜면 호출어를 가릴 때 받아 적은 글과 소리 내어 읽은 문장을 로그에 그대로 남깁니다.
    # 꺼 두면(기본) 글자 수와 걸린 시간만 남깁니다.
    speech_text: bool = False

    @field_validator("level")
    @classmethod
    def _normalize_level(cls, value: str) -> str:
        normalized = value.upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if normalized not in allowed:
            raise ValueError(f"로그 수준은 {sorted(allowed)} 가운데 하나여야 합니다")
        return normalized

    @property
    def resolved_dir(self) -> Path:
        """저장소 루트 기준으로 푼 로그 디렉터리."""
        return resolve_project_path(self.dir)


class DatabaseSettings(FridaySettings):
    """PostgreSQL 접속 정보(IF-12). 백엔드, 작업 실행기 본체, 작업자만 읽습니다."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_DB_")

    host: str = "127.0.0.1"
    port: PortNumber = 5432
    name: str = "friday"
    user: str = "friday"
    password: SecretStr
    pool_size: Annotated[int, Field(ge=1, le=50)] = 5

    @field_validator("host")
    @classmethod
    def _host_is_loopback(cls, value: str) -> str:
        return ensure_loopback_host(value)

    @property
    def url(self) -> URL:
        """SQLAlchemy 접속 URL. 비밀번호가 문자열로 드러나지 않도록 URL 객체로 돌려줍니다."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.name,
        )


class DatabaseServerSettings(FridaySettings):
    """
    프라이데이가 직접 띄우고 내리는 내장 PostgreSQL.

    설치 파일로 설치하면 PostgreSQL이 함께 놓이고, 작업 실행기가 뜰 때 띄우고 끝날 때 내립니다.
    저장소를 받아 그대로 돌릴 때처럼 함께 설치된 것이 없으면 쓰지 않고, 따로 깔아 둔 PostgreSQL에 접속합니다.

    @param enabled: 내장 PostgreSQL을 쓸지. 따로 깔아 둔 PostgreSQL을 쓰려면 false로 둡니다.
    @param bin_dir: PostgreSQL의 프로그램(`pg_ctl`, `initdb`)이 있는 폴더. 비워 두면 함께 설치된 것을 씁니다.
    @param data_dir: DB의 자료가 놓이는 폴더
    @param start_timeout_seconds: 뜨기를 기다리는 시간
    @param stop_timeout_seconds: 내려가기를 기다리는 시간
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_DB_SERVER_")

    enabled: bool = True
    bin_dir: Path | None = Field(default_factory=lambda: bundled_directory(_BUNDLED_POSTGRES))
    data_dir: Path = Path("var/pgdata")
    start_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 60.0
    stop_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 30.0

    @field_validator("bin_dir", mode="before")
    @classmethod
    def _empty_bin_dir_is_bundled(cls, value: object) -> object:
        # 비워 둔 환경변수는 함께 설치된 PostgreSQL로 읽습니다.
        if isinstance(value, str) and not value.strip():
            return bundled_directory(_BUNDLED_POSTGRES)
        return value

    @property
    def is_managed(self) -> bool:
        """프라이데이가 PostgreSQL을 직접 띄우고 내리는지."""
        return self.enabled and self.bin_dir is not None

    @property
    def resolved_data_dir(self) -> Path:
        """데이터 폴더 기준으로 푼 DB 자료의 폴더."""
        return resolve_project_path(self.data_dir)


class StorageSettings(FridaySettings):
    """Data Storage(로컬 파일 저장소, D5)의 루트 위치."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_STORAGE_")

    root: Path = Path("var/storage")

    @property
    def resolved_root(self) -> Path:
        """저장소 루트 기준으로 푼 Data Storage 루트."""
        return resolve_project_path(self.root)


class EndpointSettings(FridaySettings):
    """포트를 여는 실행 단위의 주소. 루프백만 허용합니다(NF-08)."""

    host: str = "127.0.0.1"
    port: PortNumber

    @field_validator("host")
    @classmethod
    def _host_is_loopback(cls, value: str) -> str:
        return ensure_loopback_host(value)

    @property
    def http_base_url(self) -> str:
        """HTTP 기준 주소."""
        return f"http://{self.host}:{self.port}"

    @property
    def ws_base_url(self) -> str:
        """양방향 연결(WebSocket) 기준 주소."""
        return f"ws://{self.host}:{self.port}"


class WebEndpointSettings(EndpointSettings):
    """웹 서버(EU-01)의 주소."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_WEB_")

    port: PortNumber = 3000


class BackendEndpointSettings(EndpointSettings):
    """백엔드(EU-02)의 주소."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_BACKEND_")

    port: PortNumber = 8000


class WebBackendLinkSettings(FridaySettings):
    """IF-02 웹 서버 → 백엔드 연결의 서비스 토큰."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_IF02_WEB_BACKEND_")

    token: ServiceToken


class AgentBackendLinkSettings(FridaySettings):
    """IF-03 호스트 에이전트 ↔ 백엔드 연결의 서비스 토큰과 재연결 간격."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_IF03_AGENT_BACKEND_")

    token: ServiceToken
    heartbeat_seconds: Annotated[float, Field(gt=0)] = 10.0
    reconnect_min_seconds: Annotated[float, Field(gt=0)] = 1.0
    reconnect_max_seconds: Annotated[float, Field(gt=0)] = 15.0


class ScreenAccessSettings(FridaySettings):
    """
    화면 토큰(NF-08, IF-01, IF-14). 프라이데이가 띄운 창만 화면과 API를 쓰게 합니다.

    작업 실행기가 뜰 때마다 새로 만들어 웹 서버와 호스트 에이전트의 환경변수로 줍니다. `.env`에 적지 않습니다.
    값이 없으면 웹 서버는 화면 토큰을 확인하지 않습니다(개발할 때).
    """

    model_config = SettingsConfigDict(env_prefix=SCREEN_ACCESS_ENV_PREFIX)

    # 프라이데이 화면(EU-13)의 토큰. 화면과 모든 API를 씁니다.
    main_token: ServiceToken | None = None
    # 상태 표시 화면(EU-15)의 토큰. 막과 마크의 화면과 상태 스트림만 읽습니다.
    overlay_token: ServiceToken | None = None


class AgentVoiceSettings(FridaySettings):
    """호스트 에이전트가 듣기 상태를 정할 때 쓰는 시간 값(HST-WAKE). 단위는 초입니다."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_VOICE_")

    # 답을 다 들려준 뒤 호출어 없이 말을 기다리는 시간(VO-06). 0이면 기다리지 않습니다.
    follow_up_seconds: Annotated[float, Field(ge=0, le=600)] = 8.0
    # 말소리가 이만큼 이어지면 말이 시작된 것으로 봅니다.
    speech_start_seconds: Annotated[float, Field(gt=0, le=2)] = 0.15
    # 조용함이 이만큼 이어지면 말이 끝난 것으로 봅니다(VO-03).
    speech_end_seconds: Annotated[float, Field(gt=0, le=10)] = 0.8
    # 말 끝으로 보는 조용함의 길이를 사용자의 말버릇에 맞춰 옮길지의 처음 값(처음부터 켬). 설정 창의 음성 탭에서 바꿉니다.
    # 켜면 말이 자주 끊길 때 위의 길이에서 조금씩 늘리고, 쉼이 짧으면 천천히 되돌립니다.
    adapts_speech_end: bool = True
    # 옮긴 길이의 한도. speech_end_seconds보다 짧게 두면 옮기지 않습니다.
    speech_end_max_seconds: Annotated[float, Field(gt=0, le=10)] = 1.6
    # 호출된 뒤 이만큼 말이 없으면 듣기를 그만둡니다.
    no_speech_seconds: Annotated[float, Field(gt=0, le=60)] = 5.0
    # 말 하나의 가장 긴 길이. FRIDAY_VOICE_MAX_UTTERANCE_SECONDS보다 길게 두면 넘는 부분은 백엔드가 버립니다.
    max_utterance_seconds: Annotated[float, Field(gt=0, le=600)] = 30.0
    # 말소리로 듣기 시작할 때, 시작을 알아챈 때보다 이만큼 앞의 소리부터 넘깁니다.
    pre_roll_seconds: Annotated[float, Field(ge=0, le=5)] = 0.5
    # 프라이데이가 말하는 중에 호출어가 아닌 말소리로도 끼어들 수 있는지(VO-05).
    # 반향 제거(HST-AUD-03)가 덜 지운 제 목소리를 말소리로 들으면 프라이데이가 스스로 끊깁니다.
    # 그래서 기본은 끄고, 말하는 중에는 호출어("프라이데이")로 끼어듭니다. 이 PC의 스피커와 마이크에서
    # 반향이 잘 지워지는 것을 확인했거나 헤드셋을 쓰면 켜도 됩니다.
    barge_in_on_speech: bool = False
    # 마이크를 쓸 수 없을 때 다시 해 보기까지 기다리는 시간.
    device_retry_seconds: Annotated[float, Field(gt=0, le=600)] = 2.0


class AgentWakeSettings(FridaySettings):
    """
    호스트 에이전트가 호출어와 말소리를 가릴 때 쓰는 값(HST-WAKE-01, HST-WAKE-02).

    호출어는 말의 첫머리를 작은 음성 인식 모델로 받아 적어 가립니다. 시간의 단위는 초입니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_WAKE_")

    # 호출어로 받아들이는 글. 인식기가 같은 낱말을 조금씩 다르게 받아 적으므로 여러 꼴을 둡니다.
    forms: Annotated[tuple[str, ...], Field(min_length=1)] = (
        "프라이데이",
        "프라이대이",
        "후라이데이",
        "friday",
    )
    # 말이 시작된 뒤 이만큼 모이면 인식합니다. 호출어 한 마디가 들어갈 길이입니다.
    probe_seconds: Annotated[float, Field(gt=0.3, le=5)] = 1.5
    # 호출어를 가릴 때, 조용함이 이만큼 이어지면 말이 끝난 것으로 보고 바로 인식합니다.
    speech_end_seconds: Annotated[float, Field(gt=0, le=5)] = 0.4
    # 말의 시작을 알아채기 전의 소리를 이만큼 함께 인식합니다(첫 소리가 잘리지 않게).
    pre_roll_seconds: Annotated[float, Field(ge=0, le=2)] = 0.3
    # 인식에 맡긴 뒤에도 말소리가 이만큼 더 들렸으면 호출어 뒤에 명령이 이어진 것으로 봅니다(VR-03).
    more_speech_seconds: Annotated[float, Field(gt=0, le=5)] = 0.3
    # 인식의 결과를 이만큼 기다려도 오지 않으면 그 말은 버립니다.
    result_wait_seconds: Annotated[float, Field(gt=0, le=30)] = 3.0
    # 호출만 했을 때 내는 응답음의 크기(0~1). 0이면 내지 않습니다(VR-03).
    tone_volume: Annotated[float, Field(ge=0, le=1)] = 0.3
    # 호출어를 받아 적는 Whisper 모델의 이름(tiny, base, small 등)이나 모델이 든 폴더.
    model: Annotated[str, Field(min_length=1)] = "small"
    # 모델을 돌릴 장치와 셈의 정밀도. 호출어는 늘 듣고 있으므로 GPU를 차지하지 않게 CPU로 둡니다.
    model_device: Annotated[str, Field(min_length=1)] = "cpu"
    model_compute_type: Annotated[str, Field(min_length=1)] = "int8"
    # 모델이 쓰는 CPU 스레드의 수. 0이면 라이브러리가 정합니다.
    model_cpu_threads: Annotated[int, Field(ge=0, le=64)] = 2
    # 내려받은 모델을 두는 폴더(저장소 루트 기준).
    model_cache_dir: Path = Path("var/wake-model")
    # 받아 적는 말의 언어 부호.
    language: Annotated[str, Field(min_length=2, max_length=8)] = "ko"
    # 말소리일 확률이 이 값 이상이면 말소리로 봅니다.
    vad_threshold: Annotated[float, Field(gt=0, lt=1)] = 0.5
    # 받아 적은 글이 호출어와 얼마나 비슷해야 받아들일지(strict, normal, lenient). 처음 값이고,
    # 설정 창의 음성 탭에서 바꾸면 그 값을 따릅니다. strict는 forms와 똑같아야 합니다.
    match: WakeMatch = WakeMatch.STRICT
    # 호출어를 미리 알려 주고 받아 적은 글이 호출어여도, 인식기가 알려 주는 "말이 없을 확률"이 이 값
    # 이상이면 알려 주지 않고 한 번 더 받아 적어 확인합니다. 음악이나 효과음에서 호출어를 지어내는 일을 거릅니다.
    doubt_no_speech_probability: Annotated[float, Field(gt=0, le=1)] = 0.4
    # 그 확인에서, 알려 주지 않고 받아 적은 글이 호출어와 이만큼 비슷하면 받아들입니다(자모 단위, 0~1).
    confirm_similarity: Annotated[float, Field(gt=0, le=1)] = 0.8
    # 알려 주고 받아 적은 글에 호출어가 없을 때, 알려 주지 않고 받아 적은 글이 호출어와 이만큼 비슷하면
    # 받아들입니다(0~1). match로 고른 문턱이 더 낮으면 그 문턱을 씁니다.
    unhinted_similarity: Annotated[float, Field(gt=0, le=1)] = 0.9
    # 말소리 감지 모델(Silero VAD의 ONNX 파일)의 자리. 비우면 음성 인식 라이브러리에 든 것을 씁니다.
    vad_model_path: Path | None = None

    @property
    def resolved_model_cache_dir(self) -> Path:
        """저장소 루트 기준으로 푼, 내려받은 모델을 두는 폴더."""
        return resolve_project_path(self.model_cache_dir)

    @property
    def bundled_model_dir(self) -> Path | None:
        """
        설치 파일에 함께 담긴 호출어 모델의 폴더. 이것이 있으면 내려받지 않고 바로 읽습니다.

        모델을 이름(small 등)으로 적었고, 그 이름의 모델이 설치 폴더에 있을 때만 돌려줍니다.
        모델의 폴더를 직접 적었거나 저장소를 받아 그대로 돌릴 때는 None입니다.
        """
        is_bare_name = Path(self.model).name == self.model
        if not is_bare_name:
            return None
        directory = bundled_directory(f"{_BUNDLED_WAKE_MODEL}/{self.model}")
        if directory is None or not (directory / _WAKE_MODEL_WEIGHTS).is_file():
            return None
        return directory


class AgentAudioSettings(FridaySettings):
    """호스트 에이전트의 소리 장치(HST-AUD-01~04)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_AUDIO_")

    # 마이크와 스피커를 쓸지. 끄면 음성 대화와 알람음 없이 PC 제어만 합니다.
    enabled: bool = True
    # 장치의 이름(일부만 적어도 됨). 비우면 Windows의 기본 장치를 씁니다.
    input_device: str = ""
    output_device: str = ""
    # 마이크의 소리에서 스피커로 낸 프라이데이의 소리를 지울지(HST-AUD-03). 헤드셋만 쓰면 꺼도 됩니다.
    echo_cancellation: bool = True
    # 음성을 만들지 못했을 때 말 대신 내는 안내음의 크기(VR-18). 0이면 내지 않습니다.
    failure_tone_volume: Annotated[float, Field(ge=0, le=1)] = 0.3
    # 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮출지(VR-17). Windows에서만 됩니다.
    # 처음 값이고, 설정 창의 음성 탭에서 바꾸면 그 값을 따릅니다.
    ducking_enabled: bool = True
    # 낮춘 동안의 음량. 원래 음량에 곱하는 값이라 0.3이면 30퍼센트로 낮춥니다.
    ducking_ratio: Annotated[float, Field(ge=0, lt=1)] = 0.3
    # 말이 끝난 뒤 음량을 되돌리기까지 두는 틈(초). 말이 곧 이어질 때 음량이 오르내리지 않게 합니다.
    ducking_restore_seconds: Annotated[float, Field(ge=0, le=0.9)] = 0.5
    # 낮춰 둔 음량을 적어 두는 파일. 낮춘 채로 꺼졌을 때 다음에 되돌리는 데 씁니다.
    ducking_state_path: Path = Path("var/agent/ducked-volumes.json")


class AgentPowerSettings(FridaySettings):
    """호스트 에이전트가 전원 동작을 할 때 쓰는 값(HST-CTL-05). 단위는 초입니다."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_POWER_")

    # 절전, 최대 절전, 종료, 재시작을 받아들인 뒤 실제로 하기까지 두는 틈.
    # 답을 보내고 "PC를 끕니다" 같은 말을 마칠 시간입니다. 화면 잠금은 바로 합니다.
    grace_seconds: Annotated[float, Field(ge=0, le=120)] = 8.0


class AgentScreenSettings(FridaySettings):
    """호스트 에이전트가 화면을 찍을 때 쓰는 값(HST-SCR-01)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_SCREEN_")

    # 프라이데이가 띄운 창의 제목. 화면을 찍을 때 이 창은 빼고, "지금 쓰는 창"을 고를 때도 건너뜁니다(PRE-09).
    # 제목이 이 글과 같거나, 이 글 뒤에 " - 프로그램 이름"이 붙은 창을 프라이데이의 창으로 봅니다.
    own_window_titles: tuple[str, ...] = ("FRIDAY",)


class AgentStatusSettings(FridaySettings):
    """호스트 에이전트의 트레이와 전역 단축키(HST-STAT-01~03)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_STATUS_")

    # 트레이 아이콘을 띄울지. Windows에서만 뜹니다.
    tray_enabled: bool = True
    # 전역 단축키를 들을지. Windows에서만 듣습니다.
    hotkeys_enabled: bool = True
    # 일마다의 단축키("ctrl+alt+m" 꼴). 비우면 그 일에는 단축키를 두지 않습니다.
    hotkey_call: str = "ctrl+alt+f"
    hotkey_mute: str = "ctrl+alt+m"
    hotkey_stop: str = "ctrl+alt+backspace"
    hotkey_screen_mode: str = "ctrl+alt+h"
    # 판과 기능 창을 잠깐 비켜 두거나 다시 보는 단축키(UX-01). 마크는 그대로 둡니다.
    hotkey_panels: str = "ctrl+alt+p"
    # 듣기 상태와 연결이 바뀌었는지 살펴 트레이를 고치는 간격(초).
    refresh_seconds: Annotated[float, Field(gt=0, le=5)] = 0.2
    # 긴급 정지 뒤 프라이데이의 마우스와 키보드 입력을 받지 않는 시간(초). 하던 화면 조작이 그칩니다.
    stop_block_seconds: Annotated[float, Field(ge=0, le=600)] = 5.0

    @field_validator(
        "hotkey_call", "hotkey_mute", "hotkey_stop", "hotkey_screen_mode", "hotkey_panels"
    )
    @classmethod
    def _check_key_combo(cls, value: str) -> str:
        # 뜨기 전에 잘못 적은 키를 알립니다. 빈 글은 단축키를 두지 않는다는 뜻입니다.
        text = value.strip()
        if text == "":
            return ""
        return parse_key_combo(text).to_text()

    @model_validator(mode="after")
    def _check_stop_key_and_duplicates(self) -> Self:
        # 긴급 정지는 비워 둘 수 없습니다(UI-19). 모델이 멈춰 있어도 듣는 유일한 길입니다(NF-11).
        if self.hotkey_stop == "":
            raise ValueError("긴급 정지 단축키(hotkey_stop)는 비워 둘 수 없습니다")
        # 같은 키를 두 가지 일에 쓰면 뒤의 것이 등록되지 않습니다.
        keys = [
            key
            for key in (
                self.hotkey_call,
                self.hotkey_mute,
                self.hotkey_stop,
                self.hotkey_screen_mode,
                self.hotkey_panels,
            )
            if key != ""
        ]
        if len(set(keys)) != len(keys):
            raise ValueError("같은 단축키를 두 가지 일에 쓸 수 없습니다")
        return self


class AgentDisplaySettings(FridaySettings):
    """호스트 에이전트가 띄우는 창(HST-STAT-04~06): 프라이데이 화면과 상태 표시 화면."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AGENT_DISPLAY_")

    # 창을 띄울지. Windows에서만 뜹니다. 끄면 화면 토큰을 끄고 브라우저로 엽니다.
    enabled: bool = True
    # 화면을 독점하는 프로그램(게임, 발표) 위에도 막과 마크를 띄울지(UI-12). 기본은 띄우지 않습니다.
    over_fullscreen: bool = False
    # 막과 마크의 창을 화면 캡처와 녹화에서 뺄지(UI-10, UI-12).
    capture_excluded: bool = True
    # 마크와 프라이데이 화면을 띄울 모니터(UI-12): primary(주 모니터), second(모니터 2).
    # 위의 둘과 이 값은 처음 값이고, 설정 창의 화면 탭에서 바꾸면 그 값을 따릅니다.
    mark_monitor: MarkMonitor = MarkMonitor.PRIMARY
    # 판과 기능 창을 저마다 작은 창으로 띄울지(UX-01~03). 끄면 예전처럼 주 모니터를 덮는 창 하나에 모두 그립니다.
    panel_windows_enabled: bool = True
    # 판의 창을 늘 다른 창 위에 둘지(UX-01). 처음 값이고, 설정 창의 화면 탭에서 바꾸면 그 값을 따릅니다.
    panels_on_top: bool = True
    # 프라이데이 화면에서 판 밖의 클릭을 아래 창으로 넘길지(UI-15). 켜면 그 창을 늘 위에 둡니다.
    # 끄면 창 전체가 입력을 받고, 다른 창이 앞에 올 수 있습니다.
    click_through_enabled: bool = True
    # 모니터의 구성과 화면을 독점하는 프로그램을 살피는 간격(초). 모니터를 꽂거나 뽑으면 이 안에 맞춥니다(UI-11).
    survey_seconds: Annotated[float, Field(gt=0, le=10)] = 1.0
    # 호출이 끝난 뒤 막과 마크의 창을 감추기까지 두는 시간(초). 상태 사이의 깜빡임을 막습니다.
    hide_delay_seconds: Annotated[float, Field(ge=0, le=10)] = 0.5
    # 죽은 표시 창 프로세스를 다시 띄우기까지 두는 시간(초).
    restart_seconds: Annotated[float, Field(gt=0, le=600)] = 5.0
    # 표시 창 프로세스의 실행 방법을 바꿀 때만 JSON 목록으로 적습니다. 비워 두면 기본 실행 방법을 씁니다.
    command: list[str] | None = None


class EngineLinkSettings(FridaySettings):
    """
    IF-06 백엔드·작업자 → 대화·시각 추론 서버(EU-08) 연결의 주소와 제한 시간.

    추론 서버는 자리마다 하나씩 뜨고, 이 PC 안에서만 접속을 받습니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_IF06_ENGINE_")

    host: str = "127.0.0.1"
    chat_main_port: PortNumber = 8101
    chat_fast_port: PortNumber = 8102
    trial_port: PortNumber = 8109
    connect_timeout_seconds: Annotated[float, Field(gt=0)] = 3.0
    read_timeout_seconds: Annotated[float, Field(gt=0)] = 120.0

    @field_validator("host")
    @classmethod
    def _host_is_loopback(cls, value: str) -> str:
        return ensure_loopback_host(value)

    @property
    def slot_ports(self) -> dict[str, int]:
        """자리 이름과 그 자리의 추론 서버 포트."""
        return {"chat_main": self.chat_main_port, "chat_fast": self.chat_fast_port}

    def base_url(self, slot: str) -> str:
        """
        자리의 추론 서버 주소를 만듭니다.

        @param slot: 자리 이름
        @raises KeyError 추론 서버가 없는 자리일 때
        """
        return f"http://{self.host}:{self.slot_ports[slot]}"


class SpeechLinkSettings(FridaySettings):
    """
    IF-07 백엔드 → 음성 인식 서버(EU-06)·음성 합성 서버(EU-07) 연결의 주소와 제한 시간.

    두 서버는 이 PC 안에서만 접속을 받습니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_IF07_SPEECH_")

    host: str = "127.0.0.1"
    stt_port: PortNumber = 8111
    tts_port: PortNumber = 8112
    connect_timeout_seconds: Annotated[float, Field(gt=0)] = 3.0
    # 말 하나를 글로 바꾸거나 문장 하나를 음성으로 만드는 데 기다리는 시간입니다.
    read_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0

    @field_validator("host")
    @classmethod
    def _host_is_loopback(cls, value: str) -> str:
        return ensure_loopback_host(value)

    @property
    def stt_base_url(self) -> str:
        """음성 인식 서버의 주소."""
        return f"http://{self.host}:{self.stt_port}"

    @property
    def tts_base_url(self) -> str:
        """음성 합성 서버의 주소."""
        return f"http://{self.host}:{self.tts_port}"


class SttEngineSettings(FridaySettings):
    """음성 인식 서버(EU-06)가 모델을 올리고 돌리는 방법."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_STT_")

    # Whisper 모델의 이름(large-v3-turbo 등)이나 모델이 든 폴더.
    model: Annotated[str, Field(min_length=1)] = "large-v3-turbo"
    # 내려받은 모델을 두는 폴더(저장소 루트 기준).
    model_cache_dir: Path = Path("var/stt-model")
    # 돌릴 장치(auto, cuda, cpu)와 셈의 정밀도(default, float16, int8 등).
    # auto는 GPU를 쓸 수 있으면 GPU로, 아니면 CPU로 돌립니다. 어느 GPU를 쓸지는 여기서 정하지 않습니다.
    # Windows에서는 auto일 때 cuBLAS와 cuDNN을 찾지 못하면 CPU로 돌립니다(engines/stt/gpu_libraries.py).
    device: Annotated[str, Field(min_length=1)] = "auto"
    compute_type: Annotated[str, Field(min_length=1)] = "default"
    # 받아 적는 말의 언어 부호. 비우면 모델이 알아냅니다.
    language: Annotated[str, Field(max_length=8)] = "ko"
    # 후보를 몇 개 살피며 받아 적을지. 클수록 느리고 조금 더 정확합니다.
    beam_size: Annotated[int, Field(ge=1, le=10)] = 5
    # 모델에 미리 알려 주는 낱말. 부르는 이름을 늘 같은 글로 받아 적게 합니다. 비우면 알려 주지 않습니다.
    hotwords: Annotated[str, Field(max_length=200)] = "프라이데이"

    @property
    def resolved_model_cache_dir(self) -> Path:
        """저장소 루트 기준으로 푼, 내려받은 모델을 두는 폴더."""
        return resolve_project_path(self.model_cache_dir)

    @property
    def may_use_gpu(self) -> bool:
        """GPU로 돌 수 있는 설정인지. 장치를 cpu로 못 박았을 때만 아닙니다."""
        return self.device.strip().lower() != "cpu"


# CosyVoice 대신 Windows의 음성으로 말할 때 화면에 보이는 엔진의 이름.
WINDOWS_VOICE_NAME = "Windows 음성"
# 내장 음성(Supertonic 3)으로 말할 때 화면에 보이는 엔진의 이름.
BUILTIN_VOICE_NAME = "Supertonic 3"
# 내장 음성의 모델 폴더에 꼭 있어야 하는 파일. 설치 파일을 만드는 쪽(deploy)도 이 목록으로 담습니다.
BUILTIN_TTS_MODEL_FILES: tuple[str, ...] = (
    "duration_predictor.int8.onnx",
    "text_encoder.int8.onnx",
    "vector_estimator.int8.onnx",
    "vocoder.int8.onnx",
    "tts.json",
    "unicode_indexer.bin",
    "voice.bin",
)
# 내장 음성의 목소리. 모델의 목소리 파일(voice.bin)에 이 순서로 들어 있습니다.
BuiltinSpeaker = Literal["F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5"]
BUILTIN_SPEAKERS: tuple[BuiltinSpeaker, ...] = get_args(BuiltinSpeaker)


def is_builtin_tts_model(directory: Path) -> bool:
    """
    폴더에 내장 음성의 모델 파일이 모두 있는지 봅니다.

    @param directory: 모델의 폴더
    @returns: 파일이 하나도 빠지지 않았으면 True
    """
    return all((directory / name).is_file() for name in BUILTIN_TTS_MODEL_FILES)


class TtsEngineSettings(FridaySettings):
    """
    음성 합성 서버(EU-07)가 말하는 방법.

    엔진은 셋 가운데 하나를 이 순서로 고릅니다.
    1) CosyVoice 2: 자기 Python 환경(3.10)에서만 돌아, 그 Python과 받아 둔 저장소의 위치를 둘 다 적었을 때.
    2) 내장 음성(Supertonic 3): 모델이 설치 폴더에 함께 담겨 있거나 받아 둔 폴더에 있을 때. CPU로 돕니다.
    3) Windows에 깔린 한국어 음성(SAPI): Windows에서 위의 둘을 쓸 수 없을 때.
    어느 것도 쓸 수 없으면 음성 합성 서버를 띄우지 않습니다. 어느 GPU를 쓸지는 여기서 정하지 않습니다.

    @param cosyvoice_python: CosyVoice를 깐 Python의 실행 파일
    @param cosyvoice_repo_dir: 받아 둔 CosyVoice 저장소의 폴더
    @param model_dir: 받아 둔 모델(CosyVoice2-0.5B)의 폴더(저장소 루트 기준)
    @param reference_audio_key: 목소리의 기준이 되는 녹음의 저장 키(Data Storage)
    @param reference_text_key: 그 녹음에서 말한 글이 든 파일의 저장 키
    @param speed: 말하는 빠르기(1이 보통)
    @param fp16: 반정밀도로 돌릴지. GPU 메모리를 덜 쓰지만 소리가 달라질 수 있습니다.
    @param start_timeout_seconds: 모델을 올릴 때까지 기다리는 시간
    @param request_timeout_seconds: 문장 하나를 기다리는 시간
    @param builtin_voice: CosyVoice가 설정되지 않았을 때 내장 음성으로 말할지
    @param builtin_model_dir: 내장 음성의 모델을 받아 둔 폴더(저장소 루트 기준). 설치 폴더에 함께 담긴 것이 먼저입니다.
    @param builtin_speaker: 내장 음성의 목소리(F1~F5는 여성, M1~M5는 남성)
    @param builtin_steps: 내장 음성이 소리를 다듬는 횟수. 늘리면 느려지고 소리가 고와집니다.
    @param builtin_cpu_threads: 내장 음성이 쓰는 CPU 스레드의 수
    @param windows_voice: CosyVoice와 내장 음성을 쓸 수 없을 때 Windows의 한국어 음성으로 대신 말할지
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_TTS_")

    cosyvoice_python: Path | None = None
    cosyvoice_repo_dir: Path | None = None
    model_dir: Path = Path("var/tts-model/CosyVoice2-0.5B")
    reference_audio_key: Annotated[str, Field(min_length=1)] = "speech/reference/voice.wav"
    reference_text_key: Annotated[str, Field(min_length=1)] = "speech/reference/voice.txt"
    speed: Annotated[float, Field(ge=0.5, le=2.0)] = 1.0
    fp16: bool = False
    start_timeout_seconds: Annotated[float, Field(gt=0)] = 600.0
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    builtin_voice: bool = True
    builtin_model_dir: Path = Path("var/tts-model/supertonic-3")
    builtin_speaker: BuiltinSpeaker = "F1"
    builtin_steps: Annotated[int, Field(ge=1, le=32)] = 8
    builtin_cpu_threads: Annotated[int, Field(ge=1, le=64)] = 4
    windows_voice: bool = True

    @field_validator("cosyvoice_python", "cosyvoice_repo_dir", mode="before")
    @classmethod
    def _empty_path_is_none(cls, value: object) -> object:
        # 비워 둔 환경변수가 현재 디렉터리로 읽히지 않게 합니다.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_configured(self) -> bool:
        """CosyVoice의 Python과 저장소의 위치가 모두 적혀 있는지."""
        return self.cosyvoice_python is not None and self.cosyvoice_repo_dir is not None

    @property
    def resolved_builtin_model_dir(self) -> Path:
        """저장소 루트 기준으로 푼, 내장 음성의 모델을 받아 두는 폴더."""
        return resolve_project_path(self.builtin_model_dir)

    @property
    def builtin_model_path(self) -> Path | None:
        """
        내장 음성의 모델이 실제로 놓인 폴더. 설치 폴더에 함께 담긴 것을 먼저, 없으면 받아 둔 폴더를 봅니다.

        @returns: 모델 파일이 모두 있는 폴더. 어디에도 없으면 None
        """
        bundled = bundled_directory(_BUNDLED_TTS_MODEL)
        if bundled is not None and is_builtin_tts_model(bundled):
            return bundled
        downloaded = self.resolved_builtin_model_dir
        return downloaded if is_builtin_tts_model(downloaded) else None

    @property
    def uses_builtin_voice(self) -> bool:
        """내장 음성으로 말하는지. CosyVoice를 설정하지 않았고 모델이 있을 때입니다."""
        if not self.builtin_voice or self.is_configured:
            return False
        return self.builtin_model_path is not None

    @property
    def uses_windows_voice(self) -> bool:
        """Windows의 음성(SAPI)으로 말하는지. Windows에서 CosyVoice도 내장 음성도 쓸 수 없을 때입니다."""
        can_fall_back = self.windows_voice and not self.is_configured
        return can_fall_back and not self.uses_builtin_voice and sys.platform == "win32"

    @property
    def can_speak(self) -> bool:
        """음성 합성 서버를 띄울 수 있는지(CosyVoice가 설정됐거나 내장 음성이나 Windows 음성으로 말함)."""
        return self.is_configured or self.uses_builtin_voice or self.uses_windows_voice

    @property
    def engine_name(self) -> str:
        """화면에 보일 음성 합성 엔진의 이름."""
        if self.uses_builtin_voice:
            return BUILTIN_VOICE_NAME
        if self.uses_windows_voice:
            return WINDOWS_VOICE_NAME
        return self.resolved_model_dir.name

    @property
    def resolved_model_dir(self) -> Path:
        """저장소 루트 기준으로 푼 모델 폴더."""
        return resolve_project_path(self.model_dir)


class SpeechServerSettings(FridaySettings):
    """
    작업 실행기가 음성 인식 서버(EU-06)와 음성 합성 서버(EU-07)를 띄우고 지켜보는 방법.

    @param stt_enabled: 음성 인식 서버를 작업 실행기가 띄울지. 끄면 띄우지 않습니다.
    @param tts_enabled: 음성 합성 서버를 작업 실행기가 띄울지. 켜 두어도 CosyVoice가 설정되지 않았으면 띄우지 않습니다.
    @param load_timeout_seconds: 띄운 뒤 준비될 때까지 기다리는 시간. 처음에는 모델을 내려받으므로 넉넉히 둡니다.
    @param reconcile_seconds: 운영 모드와 서버의 상태를 살피는 간격
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_SPEECH_SERVERS_")

    stt_enabled: bool = True
    tts_enabled: bool = True
    load_timeout_seconds: Annotated[float, Field(gt=0)] = 1800.0
    reconcile_seconds: Annotated[float, Field(gt=0, le=60)] = 5.0


def speech_gpu_reserve_mb(
    gpu: "GpuSettings",
    servers: SpeechServerSettings,
    stt: SttEngineSettings,
    tts: TtsEngineSettings,
) -> int:
    """
    음성 서버의 몫으로 GPU 메모리 예산에서 떼어 둘 크기를 셉니다.

    작업 실행기가 GPU로 띄우는 서버의 몫만 셉니다. 백엔드(저장 전의 확인)와 작업 실행기(올리기 전의 확인)가
    같은 값을 쓰도록 셈은 여기에만 둡니다.

    @param gpu: 서버마다의 몫이 적힌 GPU 설정
    @param servers: 서버를 띄울지의 설정
    @param stt: 음성 인식 서버의 설정
    @param tts: 음성 합성 서버의 설정
    @returns: 떼어 둘 메모리(MB)
    """
    reserved = 0
    if servers.stt_enabled and stt.may_use_gpu:
        reserved += gpu.stt_reserved_mb
    if servers.tts_enabled and tts.is_configured:
        reserved += gpu.tts_reserved_mb
    return reserved


class VoiceSettings(FridaySettings):
    """음성 대화의 한도(SVC-VOICE)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_VOICE_")

    # 말 하나로 받는 소리의 최대 길이(초). 넘는 부분은 버립니다.
    max_utterance_seconds: Annotated[float, Field(gt=0, le=600)] = 60.0
    # 재생이 끝났다는 알림을, 보낸 음성의 길이보다 이만큼 더 기다립니다(초).
    playback_margin_seconds: Annotated[float, Field(gt=0)] = 10.0
    # 부르는 이름. 멈춤 명령 앞에 붙은 이름을 떼어 낼 때 씁니다("프라이데이, 그만").
    call_name: Annotated[str, Field(min_length=1, max_length=40)] = "프라이데이"
    # 되돌릴 수 없는 동작(3등급)의 승인으로 받아들이는 음성 인식 확신도의 최저 값. 낮으면 다시 묻습니다.
    approval_min_confidence: Annotated[float, Field(ge=0, le=1)] = 0.5
    # 승인의 대답을 가려내지 못했을 때 다시 묻는 횟수. 넘으면 말없이 기다립니다.
    approval_reask_limit: Annotated[int, Field(ge=0, le=10)] = 2
    # 조용한 시간에 말하는 음량에 곱하는 비율(VR-16). 1이면 낮추지 않습니다.
    quiet_volume_ratio: Annotated[float, Field(gt=0, le=1)] = 0.5
    # 안내 음성을 미리 만들 때, 음성 합성 서버에 닿지 못하면 다시 해 보는 간격(초).
    notice_prepare_retry_seconds: Annotated[float, Field(gt=0)] = 60.0
    # 긴 답을 말하기 전에 모델로 한 번 더 줄일지. 끄면 답의 문장을 나오는 대로 끝까지 말합니다.
    summary_enabled: bool = True
    # 소리 내어 읽을 글자 수(빈칸 빼고)가 이보다 많은 답은 줄여서 말합니다. 100자가 20초쯤입니다.
    summary_min_characters: Annotated[int, Field(ge=20, le=5000)] = 100
    # 줄인 말을 기다리는 시간(초). 넘으면 답의 앞 문장만 말하고 나머지는 화면에 있다고 알립니다.
    summary_timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 8.0


class ToolGatewaySettings(FridaySettings):
    """도구 게이트웨이와 승인의 한도(SVC-TOOL, SVC-APRV)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_TOOLS_")

    # 승인을 물은 뒤 대답을 기다리는 시간(초). 넘으면 취소하고 활동 기록에 남깁니다.
    approval_wait_seconds: Annotated[float, Field(ge=5, le=600)] = 90.0
    # 내장 도구 하나의 실행 시간 제한(초). 도구가 따로 정하지 않았을 때 씁니다.
    builtin_timeout_seconds: Annotated[float, Field(gt=0, le=3600)] = 30.0
    # MCP 도구 하나의 실행 시간 제한(초).
    mcp_timeout_seconds: Annotated[float, Field(gt=0, le=3600)] = 600.0
    # 모델에 돌려주는 도구 결과의 최대 글자 수. 넘는 부분은 잘라 내고 잘랐다고 알립니다.
    result_max_characters: Annotated[int, Field(ge=200, le=200_000)] = 8000
    # 음성 명령의 수행이 이 시간(초)을 넘으면 아직 하는 중이라고 말합니다(AG-02).
    progress_notice_seconds: Annotated[float, Field(gt=0, le=600)] = 5.0
    # 그 뒤로 수행이 이어지면 이 간격(초)으로 다시 말합니다.
    progress_repeat_seconds: Annotated[float, Field(gt=0, le=3600)] = 30.0
    # 프라이데이가 조작한 창에 테두리와 꼬리표를 남겨 두는 시간(초, UI-16). 0이면 표시하지 않습니다.
    operating_mark_seconds: Annotated[float, Field(ge=0, le=60)] = 4.0


class ScreenSettings(FridaySettings):
    """화면 보기와 화면 조작의 한도(SVC-BLT-08, VI-01, PC-06)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_SCREEN_")

    # 호스트 에이전트가 화면을 찍고 화면 요소를 읽는 데 주는 시간(초).
    capture_timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 15.0
    # 모델 프로필이 그림의 크기를 정하지 않았을 때 쓰는 긴 변의 화소 수.
    default_long_side: Annotated[int, Field(ge=256, le=4096)] = 1280
    # Data Storage에 남겨 두는 캡처의 장수. 넘으면 오래된 것부터 덮어씁니다. 0이면 남기지 않습니다.
    capture_keep: Annotated[int, Field(ge=0, le=1000)] = 50
    # 모델에 알려 주는 화면 요소의 최대 수.
    max_elements: Annotated[int, Field(ge=1, le=200)] = 60
    # 화면 조작 한 번에 하는 동작의 최대 수. 넘으면 멈추고 보고합니다.
    max_actions: Annotated[int, Field(ge=1, le=30)] = 10
    # 동작 하나를 한 뒤 화면이 바뀌기를 기다리는 시간(초).
    settle_seconds: Annotated[float, Field(ge=0, le=10)] = 0.8
    # 호스트 에이전트가 동작 하나를 하는 데 주는 시간(초).
    action_timeout_seconds: Annotated[float, Field(gt=0, le=60)] = 10.0
    # 화면 조작 한 번 전체에 주는 시간(초). 넘으면 멈춥니다.
    operate_timeout_seconds: Annotated[float, Field(gt=0, le=1800)] = 300.0
    # 화면 조작으로 다루지 않는 프로그램(실행 파일의 이름, .exe는 빼고 적음).
    # 브라우저는 제출, 보내기, 결제에 등급을 따로 매기는 웹 도구로만 다룹니다.
    blocked_apps: tuple[str, ...] = ("chrome", "msedge", "firefox", "whale", "brave", "opera")


class DocumentSettings(FridaySettings):
    """그림 파일과 PDF 읽기의 한도(SVC-BLT-08, VI-03)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_DOCUMENT_")

    # 호스트 에이전트가 파일의 한 쪽을 꺼내는 데 주는 시간(초).
    render_timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 30.0
    # 모델 프로필이 그림의 크기를 정하지 않았을 때, 한 쪽을 그리는 긴 변의 화소 수.
    default_long_side: Annotated[int, Field(ge=256, le=4096)] = 1600
    # 한 번에 읽는 쪽수. 더 있으면 이어서 읽을 쪽을 알려 줍니다.
    pages_per_call: Annotated[int, Field(ge=1, le=20)] = 4
    # PDF의 한 쪽에 든 글이 이 글자 수(빈칸 빼고) 이상이면 그 글을 그대로 쓰고,
    # 모자라면 스캔한 쪽으로 보고 그림을 모델에 보여 읽습니다.
    text_layer_min_characters: Annotated[int, Field(ge=1, le=10_000)] = 40
    # 한 번에 모델에 돌려주는 글의 최대 글자 수. 넘으면 자르고 이어서 읽을 쪽을 알려 줍니다.
    max_characters: Annotated[int, Field(ge=1000, le=100_000)] = 12_000
    # 한 번 전체에 주는 시간(초). 절반이 지나면 새 쪽을 시작하지 않고 읽은 데까지 돌려줍니다.
    timeout_seconds: Annotated[float, Field(gt=0, le=1800)] = 300.0


class FeedbackSettings(FridaySettings):
    """피드백과 학습 데이터 수집의 초기값(SVC-FB, TR-13)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_FEEDBACK_")

    # 평가와 고친 답을 모을지의 초기값. 사용자가 화면에서 바꾸면 그 값이 우선합니다.
    # 지인에게 주는 PC는 false로 두어, 켜기 전에는 모으지 않게 합니다.
    collection_default: bool = True
    # 모델에 넣은 입력의 전문을 남겨 두는 날수. 피드백이 달린 턴의 것은 기한이 지나도 남깁니다.
    input_retention_days: Annotated[int, Field(ge=1, le=3650)] = 14
    # 기한이 지난 입력의 전문을 치우는 간격(시간).
    input_sweep_hours: Annotated[float, Field(gt=0, le=168)] = 6.0


class McpSettings(FridaySettings):
    """MCP 서버 연동의 한도와 위치(EX-03). 서버는 이 PC에서 띄운 프로세스만 씁니다(D8)."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_MCP_")

    # 서버를 띄워 도구 목록을 받을 때까지 기다리는 시간(초).
    connect_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 30.0
    # 서버마다 따로 주는 작업 폴더의 루트. 서버 이름의 폴더를 그 아래에 만듭니다.
    work_root: Path = Path("var/mcp")
    # 모델에 알려 주는 도구 설명의 최대 글자 수. 검토 화면에는 전문을 보입니다.
    description_max_characters: Annotated[int, Field(ge=100, le=20_000)] = 2000
    # 서버 하나에서 받아들이는 도구의 최대 수.
    max_tools_per_server: Annotated[int, Field(ge=1, le=1000)] = 100
    # 도구 정의 하나(설명, 입력 형식, 출력 형식, 주석)의 최대 크기(글자 수). 넘으면 쓸 수 없는 도구로 둡니다.
    definition_max_characters: Annotated[int, Field(ge=1000, le=1_000_000)] = 50_000

    @property
    def resolved_work_root(self) -> Path:
        """저장소 루트 기준으로 푼 작업 폴더의 루트."""
        return resolve_project_path(self.work_root)


class BrowserSettings(FridaySettings):
    """
    웹 검색과 페이지 읽기에 쓰는 Chrome(EU-10)의 설정(SVC-BLT-09, SVC-BLT-13).

    검색은 검색 엔진의 결과 페이지를 Chrome으로 열어 직접 읽습니다. 유료 검색 API는 쓰지 않습니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_BROWSER_")

    # 검색 결과 페이지의 주소. {query} 자리에 검색어가 들어갑니다.
    search_url_template: str = "https://html.duckduckgo.com/html/?q={query}"
    # 검색 결과 페이지를 사용자가 보는 Chrome 창(조작하는 창과 같은 프라이데이 전용 프로필)에서 열지.
    # 창 없이 열면 검색 엔진이 사람 확인 화면을 보내는데, 보이는 창이면 사용자가 직접 풀 수 있습니다.
    search_in_window: bool = True
    # 설치된 브라우저의 이름(Playwright의 channel). chrome_path를 주면 쓰지 않습니다.
    chrome_channel: str = "chrome"
    # 브라우저 실행 파일의 위치. 비우면 chrome_channel로 설치된 Chrome을 찾습니다.
    chrome_path: Path | None = None
    # 창을 띄우지 않고 읽을지. 사이트를 여는 조작(WB-06)은 창을 띄워서 합니다.
    headless: bool = True
    # 페이지 하나를 여는 시간 제한(초).
    navigation_timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 20.0
    # 검색 한 번에 모델에 돌려주는 결과의 수.
    search_result_limit: Annotated[int, Field(ge=1, le=20)] = 5
    # 페이지 하나에서 모델에 돌려주는 본문의 최대 글자 수.
    page_max_characters: Annotated[int, Field(ge=500, le=100_000)] = 6000
    # 접속을 허용하는 내부 주소(호스트 이름이나 IP). 그 밖의 PC 내부 주소와 사설 대역은 막습니다.
    allowed_internal_hosts: tuple[str, ...] = ()
    # 사이트를 열고 누르고 입력하는 조작(WB-06)을 창 없이 할지. 기본은 사용자가 보도록 창을 띄웁니다.
    operate_headless: bool = False
    # 조작하는 창이 쓰는 프라이데이 전용 Chrome 프로필의 위치. 사용자가 쓰는 Chrome의 프로필과 따로 둡니다.
    profile_dir: Path = Path("var/browser-profile")
    # 인터넷에 닿는지 다시 알아보는 간격(초). 검색 주소에 접속만 해 봅니다. 0이면 알아보지 않습니다.
    connectivity_check_seconds: Annotated[float, Field(ge=0, le=3600)] = 60.0
    # 인터넷에 닿는지 알아볼 때 접속을 기다리는 시간(초).
    connectivity_timeout_seconds: Annotated[float, Field(gt=0, le=30)] = 3.0

    @property
    def resolved_profile_dir(self) -> Path:
        """저장소 루트 기준으로 푼 프로필의 위치."""
        return resolve_project_path(self.profile_dir)

    @field_validator("search_url_template")
    @classmethod
    def _template_has_query(cls, value: str) -> str:
        if "{query}" not in value:
            raise ValueError("검색 주소에는 {query} 자리가 있어야 합니다")
        if not value.startswith(("https://", "http://")):
            raise ValueError("검색 주소는 http나 https로 시작해야 합니다")
        return value


class UploadLinkSettings(FridaySettings):
    """
    IF-10 화면 → 백엔드 대용량 올리기의 표와 크기 한도.

    화면이 백엔드에 직접 닿는 길은 이것 하나입니다. 웹 서버가 권한을 확인한 요청에만
    한 번 쓰고 버리는 짧은 표를 내줍니다(규칙 1).
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_IF10_UPLOAD_")

    ticket_seconds: Annotated[int, Field(ge=30, le=3600)] = 600
    max_bytes: Annotated[int, Field(ge=1)] = 64 * 1024 * 1024 * 1024
    chunk_bytes: Annotated[int, Field(ge=4096)] = 1024 * 1024


class GpuSettings(FridaySettings):
    """
    GPU 메모리의 전체 크기와 운영 모드별 예산(MB).

    어느 GPU를 쓸지는 여기서 정하지 않습니다(규칙 5). 자리 배정이 예산 안에 드는지 셈할 때만 씁니다.
    작업 실행기는 뜰 때 GPU를 재어 전체 크기와 일반 모드의 예산을 PC에 맞게 고쳐 적습니다
    (scheduler/gpu/auto_budget.py). `auto_budget`을 끄면 적어 둔 값을 그대로 씁니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_GPU_")

    total_memory_mb: Annotated[int, Field(ge=0)] = 32 * 1024
    budget_normal_mb: Annotated[int, Field(ge=0)] = 28 * 1024
    budget_yield_mb: Annotated[int, Field(ge=0)] = 9 * 1024
    # 뜰 때 GPU를 재어 전체 크기와 일반 모드의 예산을 맞출지. 일반 모드의 예산은 그때 비어 있는 메모리에서
    # `auto_headroom_mb`를 뺀 값입니다(다른 프로그램과 프라이데이의 화면이 쓸 몫을 남김).
    auto_budget: bool = True
    auto_headroom_mb: Annotated[int, Field(ge=0)] = 1024
    # 음성 인식 서버(EU-06)와 음성 합성 서버(EU-07)가 GPU에서 쓰는 메모리(MB). 재지 않은 어림이므로 PC에서 재 보고 고칩니다.
    # GPU로 띄우는 서버의 몫만 자리의 예산에서 뗍니다(`speech_gpu_reserve_mb`).
    stt_reserved_mb: Annotated[int, Field(ge=0)] = 3 * 1024
    tts_reserved_mb: Annotated[int, Field(ge=0)] = 3 * 1024
    # 작업 실행기가 GPU 메모리를 재는 간격(초). 0이면 재지 않고, 시스템 판은 모른다고 보입니다.
    monitor_seconds: Annotated[float, Field(ge=0, le=300)] = 5.0
    # 작업 실행기가 양보할 프로그램이 켜져 있는지 살피는 간격(초). 0이면 살피지 않고 운영 모드도 바꾸지 않습니다.
    yield_watch_seconds: Annotated[float, Field(ge=0, le=60)] = 3.0
    # 양보할 프로그램이 끝난 뒤 일반 모드로 돌아오기까지 기다리는 시간(초).
    yield_return_seconds: Annotated[float, Field(ge=0, le=600)] = 20.0

    def budget_for(self, mode: OperatingMode, *, reserved_mb: int = 0) -> int:
        """
        운영 모드에서 자리의 모델이 쓸 수 있는 예산을 내줍니다.

        모드의 예산에서 음성 서버의 몫을 뺀 값입니다. 최소 모드는 GPU에 아무것도 올리지 않으므로 0입니다.
        양보 모드의 예산은 일반 모드의 예산을 넘지 않습니다(GPU를 양보하는 때라 더 쓸 수 없습니다).

        @param mode: GPU 운영 모드
        @param reserved_mb: 음성 서버의 몫으로 떼어 둘 메모리(`speech_gpu_reserve_mb`의 값)
        @returns 예산(MB). 전체 크기를 넘지 않고 0보다 작지 않습니다.
        """
        if mode is OperatingMode.MINIMAL:
            return 0
        budgets = {
            OperatingMode.NORMAL: self.budget_normal_mb,
            OperatingMode.YIELD: min(self.budget_yield_mb, self.budget_normal_mb),
        }
        mode_budget = min(budgets[mode], self.total_memory_mb)
        return max(mode_budget - reserved_mb, 0)

    @property
    def status_max_age_seconds(self) -> float:
        """잰 값을 믿는 시간(초). 간격의 세 배이고, 한두 번 늦어도 모른다고 하지 않게 15초는 둡니다."""
        return max(self.monitor_seconds * 3, 15.0)


class JobQueueSettings(FridaySettings):
    """작업 큐(SCH-QUEUE)를 살피는 간격과, 멈춘 작업을 되돌리는 기준."""

    model_config = SettingsConfigDict(env_prefix="FRIDAY_JOBS_")

    poll_seconds: Annotated[float, Field(gt=0, le=60)] = 2.0
    heartbeat_seconds: Annotated[float, Field(gt=0, le=300)] = 10.0
    stale_seconds: Annotated[float, Field(gt=0)] = 120.0
    max_attempts: Annotated[int, Field(ge=1, le=10)] = 2
    download_timeout_seconds: Annotated[float, Field(gt=0)] = 60.0
    download_retries: Annotated[int, Field(ge=0, le=20)] = 5


class AutoScoreSettings(FridaySettings):
    """
    평가가 없는 답에 쉬는 시간마다 자동으로 점수를 매기는 방식(SCH-JOBS, TR-10).

    @param tick_seconds: 쉬는 시간인지, 점수를 매길 답이 있는지 살피는 간격
    @param quiet_seconds: 마지막 대화 뒤로 이만큼 조용하면 쉬는 시간으로 봅니다.
    @param reask_seconds: 답을 들은 뒤 이 시간 안에 이어서 한 말만 "다시 물음"으로 봅니다.
    @param batch_size: 자동 신호를 한 번에 읽는 답의 수
    @param judge_batch_size: 작업 한 번에 채점 모델이 보는 답의 수
    @param judge_max_tokens: 채점 모델의 답의 최대 토큰 수
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_AUTO_SCORE_")

    tick_seconds: Annotated[float, Field(gt=0, le=3600)] = 60.0
    quiet_seconds: Annotated[float, Field(gt=0, le=86400)] = 600.0
    reask_seconds: Annotated[float, Field(gt=0, le=3600)] = 300.0
    batch_size: Annotated[int, Field(ge=1, le=500)] = 50
    judge_batch_size: Annotated[int, Field(ge=1, le=200)] = 20
    judge_max_tokens: Annotated[int, Field(ge=32, le=2048)] = 256


class ScheduleClockSettings(FridaySettings):
    """
    예약 시계(SCH-TIME)가 시각이 된 예약을 살피는 간격과, 놓친 것으로 치는 기준.

    @param tick_seconds: 시각이 된 예약을 살피는 간격
    @param grace_seconds: 이만큼까지 늦은 것은 제때로 치고 그대로 수행합니다. 더 늦으면 놓친 예약입니다.
    @param batch_size: 한 번에 처리하는 예약의 최대 건수
    @param command_wait_seconds: 명령 예약(SC-04)의 시각에 모델이 준비되지 않았을 때 기다리는 시간.
        이 시간이 지나도 준비되지 않으면 실패로 남깁니다.
    @param command_retry_seconds: 모델이 준비됐는지 다시 보는 간격
    @param command_timeout_seconds: 명령 예약 하나를 수행하는 시간의 한도
    @param shutdown_idle_seconds: "끝나면 다시 끄기"(PW-04)를 할 때, 사용자의 입력이 이만큼 없었어야 끕니다.
        그보다 최근에 키보드나 마우스를 썼으면 PC를 쓰고 있는 것으로 보고 끄지 않습니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_SCHEDULES_")

    tick_seconds: Annotated[float, Field(gt=0, le=30)] = 1.0
    grace_seconds: Annotated[float, Field(ge=0, le=3600)] = 300.0
    batch_size: Annotated[int, Field(ge=1, le=500)] = 50
    command_wait_seconds: Annotated[float, Field(ge=0, le=7200)] = 600.0
    command_retry_seconds: Annotated[float, Field(gt=0, le=600)] = 10.0
    command_timeout_seconds: Annotated[float, Field(gt=0, le=7200)] = 900.0
    shutdown_idle_seconds: Annotated[float, Field(ge=0, le=86400)] = 300.0


class WakeSettings(FridaySettings):
    """
    예약의 시각에 PC를 깨우는 방식(SCH-PWR, SC-05, PW-02).

    @param lead_seconds: 예약보다 이만큼 먼저 깨웁니다. PC가 절전이나 최대 절전에서 돌아오는 데 드는 시간입니다.
    @param tick_seconds: 깨울 시각과, 깨워 둘 일이 있는지를 다시 살피는 간격
    @param hold_seconds: 끝나지 않은 채 남은 수행 기록이 PC를 깨워 두는 가장 긴 시간.
        백엔드가 내려가 있어 끝나지 않는 기록 때문에 PC가 내내 잠들지 못하는 일을 막습니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_WAKE_")

    lead_seconds: Annotated[float, Field(ge=0, le=1800)] = 120.0
    tick_seconds: Annotated[float, Field(gt=0, le=60)] = 5.0
    hold_seconds: Annotated[float, Field(gt=0, le=86400)] = 3600.0


class BriefingSettings(FridaySettings):
    """
    프라이데이를 켤 때 하는 인사 브리핑(PRO-03의 첫 단계).

    시간대에 맞는 인사, 정한 지역의 지금 기온과 날씨, 오늘 남은 예약(있을 때)을 말합니다.
    날씨는 Open-Meteo(키가 필요 없는 공개 날씨 API)에 지역의 좌표만 보내 묻습니다.

    @param enabled: 켤 때 브리핑할지
    @param place: 날씨를 알아볼 지역의 이름(예: 서울, 수원시, Busan). 비우면 날씨를 말하지 않습니다.
        말로 정한 지역("브리핑 지역을 부산으로 바꿔 줘")이 있으면 그것을 씁니다.
    @param latitude: 지역의 위도. 경도와 함께 적으면 이름으로 찾지 않고 이 좌표를 씁니다.
    @param longitude: 지역의 경도
    @param min_gap_minutes: 이 시간 안에 이미 브리핑했으면 다시 켜져도 하지 않습니다(백엔드만 다시 뜬 경우)
    @param wait_seconds: 켠 뒤 호스트 에이전트와 음성 합성이 준비되기를 기다리는 가장 긴 시간
    @param weather_timeout_seconds: 날씨를 묻는 요청 하나의 시간 한도
    @param weather_geocoding_url: 지역의 이름으로 좌표를 찾는 Open-Meteo의 주소
    @param weather_forecast_url: 좌표로 날씨를 묻는 Open-Meteo의 주소
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_BRIEFING_")

    enabled: bool = True
    place: Annotated[str, Field(max_length=60)] = "서울"
    latitude: Annotated[float | None, Field(ge=-90, le=90)] = None
    longitude: Annotated[float | None, Field(ge=-180, le=180)] = None
    min_gap_minutes: Annotated[int, Field(ge=0, le=1440)] = 60
    wait_seconds: Annotated[float, Field(gt=0, le=1800)] = 300.0
    weather_timeout_seconds: Annotated[float, Field(gt=0, le=30)] = 6.0
    # 날씨 서비스의 주소(규칙 9). 같은 모양으로 답하는 다른 서버(직접 띄운 Open-Meteo)를 쓸 때 바꿉니다.
    weather_geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"
    weather_forecast_url: str = "https://api.open-meteo.com/v1/forecast"

    @field_validator("weather_geocoding_url", "weather_forecast_url")
    @classmethod
    def _weather_url_is_http(cls, value: str) -> str:
        if not value.startswith(("https://", "http://")):
            raise ValueError("날씨 서비스의 주소는 http나 https로 시작해야 합니다")
        return value


class AlarmSettings(FridaySettings):
    """
    알람이 울리는 방식(SC-02).

    @param max_ring_seconds: 대답이 없을 때 울리기를 그치는 시간. 그친 알람은 대답 없음으로 남깁니다.
    @param snooze_minutes: "조금만 더"라고만 했을 때 다시 울리기까지의 시간(분)
    @param max_snooze_minutes: 다시 울리게 미룰 수 있는 가장 긴 시간(분)
    @param start_volume: 울리기 시작할 때의 소리 크기(0~1)
    @param ramp_seconds: 소리가 가장 커질 때까지 걸리는 시간
    @param reminder_answer_seconds: 알림(SC-03)을 말한 뒤 호출어 없이 대답("꺼 줘", "5분 뒤에 다시")을
        듣는 시간. 이 시간이 지나면 화면의 단추로만 끄거나 미룹니다.
    @param notice_tick_seconds: 백엔드가 울리는 알람과 알림, 놓친 예약을 살피는 간격
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_ALARM_")

    max_ring_seconds: Annotated[float, Field(gt=0, le=7200)] = 1800.0
    snooze_minutes: Annotated[int, Field(ge=1, le=60)] = 5
    max_snooze_minutes: Annotated[int, Field(ge=1, le=180)] = 60
    start_volume: Annotated[float, Field(gt=0, le=1)] = 0.2
    ramp_seconds: Annotated[float, Field(ge=0, le=600)] = 60.0
    reminder_answer_seconds: Annotated[float, Field(ge=0, le=600)] = 30.0
    notice_tick_seconds: Annotated[float, Field(gt=0, le=30)] = 1.0


class SchedulerAgentLinkSettings(FridaySettings):
    """
    IF-08 작업 실행기 ↔ 호스트 에이전트 연결. 작업 실행기가 듣고 호스트 에이전트가 붙습니다.

    이 PC 안에서만 접속을 받습니다. 알람을 울리라는 지시가 이 연결로 갑니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_IF08_SCHEDULER_AGENT_")

    token: ServiceToken
    host: str = "127.0.0.1"
    # 0이면 비어 있는 포트를 잡습니다(테스트에서 씁니다).
    port: Annotated[int, Field(ge=0, le=65535)] = 8120
    reconnect_min_seconds: Annotated[float, Field(gt=0)] = 1.0
    reconnect_max_seconds: Annotated[float, Field(gt=0)] = 15.0

    @property
    def url(self) -> str:
        """호스트 에이전트가 붙을 주소."""
        return f"ws://{self.host}:{self.port}"


class InferenceServerSettings(FridaySettings):
    """
    대화·시각 추론 서버(EU-08, llama.cpp 서버)를 띄우는 방법.

    실행 파일의 위치는 PC마다 다르므로 환경변수로 받습니다. 비워 두면 함께 설치된 llama-server를 쓰고,
    그것도 없으면 추론 서버를 띄우지 않아 대화 모델의 가져오기는 시험 적재에서 멈춥니다. 어느 GPU를 쓸지는 여기서 정하지 않습니다(규칙 5).
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_ENGINE_")

    llama_server_path: Path | None = Field(
        default_factory=lambda: bundled_program(_BUNDLED_LLAMA, _LLAMA_SERVER_PROGRAM)
    )
    llama_server_args: list[str] = ["--n-gpu-layers", "999", "--jinja"]
    load_timeout_seconds: Annotated[float, Field(gt=0)] = 300.0
    reconcile_seconds: Annotated[float, Field(gt=0, le=60)] = 2.0
    nvidia_smi_path: Path | None = None

    @field_validator("llama_server_path", mode="before")
    @classmethod
    def _empty_llama_server_is_bundled(cls, value: object) -> object:
        # 비워 둔 환경변수는 함께 설치된 llama-server로 읽습니다. 함께 설치된 것이 없으면 None입니다.
        if isinstance(value, str) and not value.strip():
            return bundled_program(_BUNDLED_LLAMA, _LLAMA_SERVER_PROGRAM)
        return value

    @field_validator("nvidia_smi_path", mode="before")
    @classmethod
    def _empty_path_is_none(cls, value: object) -> object:
        # 비워 둔 환경변수가 현재 디렉터리로 읽히지 않게 합니다.
        if isinstance(value, str) and not value.strip():
            return None
        return value


class BackupSettings(FridaySettings):
    """
    백업(NF-19)을 만드는 방식. 주기는 화면의 설정에서 고르고, 여기에는 그 밖의 값을 둡니다.

    @param pg_dump_path: DB를 떠 내는 프로그램(pg_dump)의 이름이나 위치
    @param pg_restore_path: 떠 낸 DB를 되살리는 프로그램(pg_restore)의 이름이나 위치
    @param hour: 자동 백업을 하는 시(사용자의 시간대, 0~23)
    @param keep: 남겨 둘 백업 파일의 수. 넘치면 오래된 것부터 지웁니다.
    @param tick_seconds: 백업할 때가 됐는지 살피는 간격
    @param timeout_seconds: DB를 떠 내거나 되살리는 데 주는 시간의 한도
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_BACKUP_")

    pg_dump_path: str = "pg_dump"
    pg_restore_path: str = "pg_restore"
    hour: Annotated[int, Field(ge=0, le=23)] = 3
    keep: Annotated[int, Field(ge=1, le=365)] = 7
    tick_seconds: Annotated[float, Field(gt=0, le=3600)] = 300.0
    timeout_seconds: Annotated[float, Field(gt=0, le=86400)] = 1800.0

    @field_validator("pg_dump_path", "pg_restore_path")
    @classmethod
    def _prefer_bundled_postgres(cls, value: str) -> str:
        # 이름만 적혀 있으면 함께 설치된 PostgreSQL의 프로그램을 씁니다. 내장 DB와 같은 판이어야 하기 때문입니다.
        return prefer_bundled_program(_BUNDLED_POSTGRES, value)


class StartupSettings(FridaySettings):
    """
    작업 실행기가 뜰 때 하는 준비.

    @param migrate: DB의 변경 이력을 최신으로 올릴지. 끄면 `python -m shared.db.migrate upgrade`를 직접 돌려야 합니다.
    @param database_wait_seconds: DB가 아직 뜨지 않았을 때 기다리는 시간. 지나면 올리지 못한 채로 시작합니다.
    @param database_retry_seconds: 다시 해 보는 간격
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_STARTUP_")

    migrate: bool = True
    database_wait_seconds: Annotated[float, Field(ge=0, le=600)] = 60.0
    database_retry_seconds: Annotated[float, Field(gt=0, le=60)] = 3.0


class WatchSettings(FridaySettings):
    """
    프로세스 감시(SCH-WATCH)의 주기와 재시작 정책.

    기본값은 PW-07의 기준(강제 종료 뒤 30초 안에 복구)을 지키도록 잡았습니다.
    명령을 비워 두면 저장소 안의 기본 실행 방법을 씁니다.
    """

    model_config = SettingsConfigDict(env_prefix="FRIDAY_WATCH_")

    poll_seconds: Annotated[float, Field(gt=0, le=10)] = 2.0
    startup_grace_seconds: Annotated[float, Field(gt=0)] = 60.0
    health_timeout_seconds: Annotated[float, Field(gt=0)] = 3.0
    unhealthy_threshold: Annotated[int, Field(ge=1)] = 3
    restart_min_seconds: Annotated[float, Field(gt=0)] = 1.0
    restart_max_seconds: Annotated[float, Field(gt=0, le=20)] = 15.0
    max_failures: Annotated[int, Field(ge=1)] = 5
    failure_window_seconds: Annotated[float, Field(gt=0)] = 300.0
    stop_timeout_seconds: Annotated[float, Field(gt=0)] = 10.0
    web_command: list[str] | None = None
    # 웹 서버를 띄울 Node.js의 위치. 비워 두면 함께 설치된 것을 쓰고, 그것도 없으면 PATH에서 찾습니다.
    node_path: Path | None = Field(
        default_factory=lambda: bundled_program(_BUNDLED_NODE, _NODE_PROGRAM)
    )
    backend_command: list[str] | None = None
    agent_command: list[str] | None = None
    # 뜰 때마다 화면 토큰을 만들어 웹 서버와 호스트 에이전트에 줄지(NF-08). 끄면 이 PC의 어느 브라우저로도
    # 화면이 열립니다. 개발할 때와 표시 창을 쓸 수 없을 때만 끕니다.
    screen_tokens_enabled: bool = True
    # 구성 요소가 거듭 멈추면 운영체제의 알림 창으로 알릴지(PW-07). 끄면 로그에만 남깁니다.
    failure_dialog_enabled: bool = True
    # 같은 구성 요소의 알림 창을 다시 띄우기까지 두는 간격(초). 계속 멈추는 동안 창이 몇 분마다 뜨지 않게 합니다.
    failure_dialog_repeat_seconds: Annotated[float, Field(ge=0)] = 3600.0

    @field_validator("node_path", mode="before")
    @classmethod
    def _empty_node_path_is_bundled(cls, value: object) -> object:
        # 비워 둔 환경변수는 함께 설치된 Node.js로 읽습니다. 함께 설치된 것이 없으면 None입니다.
        if isinstance(value, str) and not value.strip():
            return bundled_program(_BUNDLED_NODE, _NODE_PROGRAM)
        return value
