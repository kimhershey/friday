"""
@file keys.py
@description Data Storage 어댑터(CMN-STORE-02) — 저장 키 규칙입니다.
@module shared.storage.keys

저장 키는 "종류/이름" 꼴의 상대 이름입니다. 실제 디스크 위치는 어댑터가 환경변수로 받은
루트와 합쳐 정하므로, DB에는 절대경로가 들어가지 않습니다(규칙 6, NF-16).
"""

import re
from dataclasses import dataclass

# 저장할 수 있는 종류. 새 종류는 여기에 더합니다.
STORAGE_KINDS: frozenset[str] = frozenset(
    {
        "models",  # 모델 파일(외부에서 학습한 결과물 포함)
        "samples",  # 학습 표본
        "exports",  # 내보내기 묶음
        "speech",  # 미리 합성한 음성
        "backups",  # 백업
        "captures",  # 화면을 찍은 그림
        "traces",  # 턴마다 모델에 넣은 입력의 전문
    }
)

_SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
_MAX_SEGMENTS = 8


class InvalidStorageKeyError(ValueError):
    """저장 키가 규칙에 맞지 않을 때의 오류."""


@dataclass(frozen=True)
class StorageKey:
    """
    Data Storage의 파일 하나를 가리키는 키.

    @param kind: 종류. `STORAGE_KINDS` 가운데 하나
    @param name: 종류 안에서의 이름. 빗금(/)으로 하위 묶음을 나눌 수 있습니다.
    """

    kind: str
    name: str

    def __post_init__(self) -> None:
        if self.kind not in STORAGE_KINDS:
            raise InvalidStorageKeyError(f"등록되지 않은 저장 종류입니다: {self.kind}")

        segments = self.name.split("/")
        if len(segments) > _MAX_SEGMENTS:
            raise InvalidStorageKeyError("저장 키의 단계가 너무 깊습니다")

        # 조각마다 검사해 절대경로, 상위 이동(..), 역빗금, 드라이브 글자를 모두 막습니다.
        for segment in segments:
            if segment in {".", ".."} or not _SEGMENT_PATTERN.fullmatch(segment):
                raise InvalidStorageKeyError(f"저장 키에 쓸 수 없는 이름입니다: {self.name}")

    @property
    def segments(self) -> tuple[str, ...]:
        """종류와 이름을 조각으로 나눈 값."""
        return (self.kind, *self.name.split("/"))

    @classmethod
    def parse(cls, text: str) -> "StorageKey":
        """
        "종류/이름" 꼴의 글을 저장 키로 풉니다.

        @param text: DB 등에 저장된 키 글
        @returns: 검증된 저장 키
        @raises InvalidStorageKeyError: 규칙에 맞지 않을 때
        """
        kind, separator, name = text.partition("/")
        if not separator or not name:
            raise InvalidStorageKeyError(f"저장 키는 '종류/이름' 꼴이어야 합니다: {text}")
        return cls(kind=kind, name=name)

    def __str__(self) -> str:
        return f"{self.kind}/{self.name}"


def model_file_key(model_id: str, extension: str) -> StorageKey:
    """
    모델 파일의 저장 키를 만듭니다. 백엔드(올리기)와 작업 실행기(내려받기)가 같은 규칙을 씁니다.

    @param model_id: 모델 번호(글)
    @param extension: 파일 형식의 확장자(예: gguf)
    @returns "models/<모델 번호>/model.<확장자>" 꼴의 저장 키
    """
    return StorageKey(kind="models", name=f"{model_id}/model.{extension}")


def screen_capture_key(index: int) -> StorageKey:
    """
    화면을 찍은 그림의 저장 키를 만듭니다. 정해 둔 장수만 돌려 가며 써서 오래된 그림은 덮어씁니다.

    @param index: 돌려 쓰는 자리의 번호(0부터)
    @returns "captures/screen/<번호>.png" 꼴의 저장 키
    """
    return StorageKey(kind="captures", name=f"screen/{index:04d}.png")


def dataset_export_key(version: int, file_name: str) -> StorageKey:
    """
    학습 데이터 묶음에 드는 파일의 저장 키를 만듭니다. 백엔드(지우기)와 작업 실행기(만들기)가 같은 규칙을 씁니다.

    @param version: 묶음의 버전(1부터)
    @param file_name: 묶음 안의 파일 이름
    @returns "exports/v<버전>/<파일 이름>" 꼴의 저장 키
    """
    return StorageKey(kind="exports", name=f"v{version:04d}/{file_name}")
