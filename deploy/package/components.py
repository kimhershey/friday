"""
@file components.py
@description 설치 파일 만들기 — 설치 파일에 함께 담는 바깥 프로그램의 판, 받는 곳, 체크섬, 라이선스를 한곳에 적습니다.
@module deploy.package.components

받은 파일은 여기 적힌 SHA-256과 견주어, 다르면 담지 않습니다. 판을 올릴 때는 주소와 체크섬을 함께 고칩니다.
체크섬은 배포하는 쪽이 공개한 값입니다(PostgreSQL은 주소 뒤에 `.sha256`, llama.cpp는 릴리스 쪽의 파일 목록,
Hugging Face의 모델은 커밋에 적힌 LFS의 SHA-256이나 그 커밋의 파일에서 센 값, 내장 음성의 모델은 받은 묶음에서 센 값).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Component:
    """
    함께 담는 바깥 프로그램 하나.

    @param name: 이름
    @param version: 판
    @param url: 받는 주소(https)
    @param sha256: 받은 파일의 SHA-256
    @param license: 라이선스의 이름
    @param homepage: 프로그램의 누리집
    """

    name: str
    version: str
    url: str
    sha256: str
    license: str
    homepage: str

    @property
    def file_name(self) -> str:
        """받아 둘 파일의 이름."""
        return self.url.rsplit("/", 1)[-1]


_LLAMA_TAG = "b12939"
_LLAMA_RELEASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{_LLAMA_TAG}"

# EDB가 "다른 프로그램의 설치 파일에 넣는 용도"로 내는, 설치 프로그램 없는 PostgreSQL 묶음.
POSTGRES = Component(
    name="PostgreSQL",
    version="17.12",
    url="https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip",
    sha256="a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08",
    license="PostgreSQL License",
    homepage="https://www.postgresql.org/",
)

# 대화·시각 추론 서버. NVIDIA GPU용(CUDA 12.4) 빌드입니다.
LLAMA_SERVER = Component(
    name="llama.cpp (llama-server)",
    version=_LLAMA_TAG,
    url=f"{_LLAMA_RELEASE}/llama-{_LLAMA_TAG}-bin-win-cuda-12.4-x64.zip",
    sha256="811c10c86ebef91d22bc03cf74c031f6f34f7fdfd1861002525cce0d5e05417b",
    license="MIT",
    homepage="https://github.com/ggml-org/llama.cpp",
)

# llama-server가 쓰는 NVIDIA CUDA 런타임의 DLL. llama.cpp가 릴리스에 함께 올리는 재배포용 묶음입니다.
CUDA_RUNTIME = Component(
    name="NVIDIA CUDA runtime",
    version="12.4",
    url=f"{_LLAMA_RELEASE}/cudart-llama-bin-win-cuda-12.4-x64.zip",
    sha256="8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
    license="NVIDIA CUDA Toolkit EULA (redistributable components)",
    homepage="https://docs.nvidia.com/cuda/eula/index.html",
)

DOWNLOADED_COMPONENTS = (POSTGRES, LLAMA_SERVER, CUDA_RUNTIME)

_TTS_MODEL_DATE = "2026-05-11"
# 런타임 패키지에서 내장 음성의 모델을 두는 폴더의 이름. 설정(`shared.config.settings`)이 찾는 이름과 같습니다.
TTS_MODEL_FOLDER = "supertonic-3"

# 프라이데이에 내장하는 음성 합성 모델. Supertone의 Supertonic 3를 sherpa-onnx가 8비트로 줄여 올린 묶음입니다.
# 모델은 BigScience OpenRAIL-M 라이선스라 쓰임새의 제한이 있습니다. 라이선스 글을 함께 담습니다.
TTS_MODEL = Component(
    name="Supertonic 3 (sherpa-onnx int8)",
    version=_TTS_MODEL_DATE,
    url=(
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
        f"sherpa-onnx-supertonic-3-tts-int8-{_TTS_MODEL_DATE}.tar.bz2"
    ),
    sha256="82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427",
    license="BigScience OpenRAIL-M (model weights, with use restrictions)",
    homepage="https://huggingface.co/Supertone/supertonic-3",
)


@dataclass(frozen=True)
class ModelBundle:
    """
    함께 담는 모델 하나. 파일 여러 개로 이뤄집니다.

    @param name: 이름
    @param version: 판(받는 커밋)
    @param license: 라이선스의 이름
    @param homepage: 모델의 누리집
    @param folder: 런타임 패키지에서 모델을 두는 폴더의 이름. 설정에 적는 모델의 이름과 같습니다.
    @param files: 받을 파일. 파일마다 주소와 체크섬을 고정합니다.
    """

    name: str
    version: str
    license: str
    homepage: str
    folder: str
    files: tuple[Component, ...]


_WAKE_MODEL_REPO = "https://huggingface.co/Systran/faster-whisper-small"
_WAKE_MODEL_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
_WAKE_MODEL_NAME = "faster-whisper-small"
_WAKE_MODEL_LICENSE = "MIT"
_WAKE_MODEL_FILES = (
    ("model.bin", "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
    ("config.json", "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
    ("tokenizer.json", "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    ("vocabulary.txt", "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
)

# 호출어 "프라이데이"를 가리는 작은 Whisper 모델(OpenAI Whisper small을 CTranslate2로 바꾼 것).
# 처음 켰을 때 내려받느라 몇 분 동안 호출어를 듣지 못하는 일이 없게 설치 파일에 함께 담습니다.
WAKE_MODEL = ModelBundle(
    name=f"{_WAKE_MODEL_NAME} (OpenAI Whisper small)",
    version=_WAKE_MODEL_REVISION,
    license=_WAKE_MODEL_LICENSE,
    homepage=_WAKE_MODEL_REPO,
    folder="small",
    files=tuple(
        Component(
            name=f"{_WAKE_MODEL_NAME} {file_name}",
            version=_WAKE_MODEL_REVISION,
            url=f"{_WAKE_MODEL_REPO}/resolve/{_WAKE_MODEL_REVISION}/{file_name}",
            sha256=sha256,
            license=_WAKE_MODEL_LICENSE,
            homepage=_WAKE_MODEL_REPO,
        )
        for file_name, sha256 in _WAKE_MODEL_FILES
    ),
)
