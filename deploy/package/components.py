"""
@file components.py
@description 설치 파일 만들기 — 설치 파일에 함께 담는 바깥 프로그램의 판, 받는 곳, 체크섬, 라이선스를 한곳에 적습니다.
@module deploy.package.components

받은 파일은 여기 적힌 SHA-256과 견주어, 다르면 담지 않습니다. 판을 올릴 때는 주소와 체크섬을 함께 고칩니다.
체크섬은 배포하는 쪽이 공개한 값입니다(PostgreSQL은 주소 뒤에 `.sha256`, llama.cpp는 릴리스 쪽의 파일 목록).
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
