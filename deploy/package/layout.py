"""
@file layout.py
@description 설치 파일 만들기 — 런타임 패키지(설치 폴더)의 모양을 한곳에 적습니다.
@module deploy.package.layout

    Friday.exe, friday-cli.exe      실행 파일과 명령줄 도구
    app/                            프라이데이의 코드(저장소 루트와 같은 모양), 웹 화면의 빌드
    runtime/python/                 Python과 의존성
    runtime/node/                   Node.js
    runtime/pgsql/                  PostgreSQL(내장 DB)
    runtime/llama/                  llama-server와 CUDA 런타임
    runtime/wake-model/small/       호출어를 가리는 Whisper 모델
    runtime/tts-model/supertonic-3/ 내장 음성(Supertonic 3)의 모델
    licenses/                       라이선스와 함께 담은 구성 요소의 목록

런타임 폴더 안의 이름은 설정(`shared.config.settings`)이 함께 설치된 프로그램을 찾는 이름과 같아야 합니다.
"""

from dataclasses import dataclass
from pathlib import Path

APP_FOLDER = "app"
RUNTIME_FOLDER = "runtime"
LICENSES_FOLDER = "licenses"
PYTHON_FOLDER = "python"
NODE_FOLDER = "node"
POSTGRES_FOLDER = "pgsql"
LLAMA_FOLDER = "llama"
WAKE_MODEL_FOLDER = "wake-model"
TTS_MODEL_FOLDER = "tts-model"
GUI_LAUNCHER = "Friday.exe"
CLI_LAUNCHER = "friday-cli.exe"


@dataclass(frozen=True)
class PackageLayout:
    """
    만들고 있는 런타임 패키지의 폴더들.

    @param root: 패키지의 루트(설치하면 설치 폴더가 되는 곳)
    """

    root: Path

    @property
    def app(self) -> Path:
        """프라이데이의 코드가 놓이는 폴더."""
        return self.root / APP_FOLDER

    @property
    def web(self) -> Path:
        """웹 화면의 빌드가 놓이는 폴더."""
        return self.app / "web"

    @property
    def runtime(self) -> Path:
        """함께 담는 프로그램이 놓이는 폴더."""
        return self.root / RUNTIME_FOLDER

    @property
    def python(self) -> Path:
        """Python이 놓이는 폴더."""
        return self.runtime / PYTHON_FOLDER

    @property
    def node(self) -> Path:
        """Node.js가 놓이는 폴더."""
        return self.runtime / NODE_FOLDER

    @property
    def postgres(self) -> Path:
        """PostgreSQL이 놓이는 폴더."""
        return self.runtime / POSTGRES_FOLDER

    @property
    def llama(self) -> Path:
        """llama-server가 놓이는 폴더."""
        return self.runtime / LLAMA_FOLDER

    @property
    def wake_model(self) -> Path:
        """호출어를 가리는 모델들이 놓이는 폴더. 그 안에 모델의 이름으로 된 폴더가 있습니다."""
        return self.runtime / WAKE_MODEL_FOLDER

    @property
    def tts_model(self) -> Path:
        """내장 음성의 모델들이 놓이는 폴더. 그 안에 모델의 이름으로 된 폴더가 있습니다."""
        return self.runtime / TTS_MODEL_FOLDER

    @property
    def licenses(self) -> Path:
        """라이선스가 놓이는 폴더."""
        return self.root / LICENSES_FOLDER
