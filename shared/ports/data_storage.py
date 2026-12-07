"""
@file data_storage.py
@description 인터페이스(CMN-PORT-01) — Data Storage에 파일을 넣고 꺼내는 약속입니다.
@module shared.ports.data_storage

모델 파일, 학습 표본, 내보내기 묶음, 미리 합성한 음성처럼 큰 파일은 DB가 아니라
Data Storage에 두고, DB에는 저장 키만 남깁니다(규칙 6, NF-16).
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from shared.storage.keys import StorageKey


class StorageObjectNotFoundError(Exception):
    """저장 키에 해당하는 파일이 없을 때의 오류."""

    def __init__(self, key: StorageKey) -> None:
        super().__init__(f"Data Storage에 없는 키입니다: {key}")
        self.key = key


@dataclass(frozen=True)
class StoredObject:
    """
    저장된 파일 하나의 정보.

    @param key: 저장 키
    @param size_bytes: 크기(바이트)
    @param modified_at: 마지막으로 바뀐 시각(UTC)
    """

    key: StorageKey
    size_bytes: int
    modified_at: datetime


class DataStorage(Protocol):
    """Data Storage 인터페이스. 구현은 `shared/storage/`의 어댑터가 맡습니다."""

    async def write_bytes(self, key: StorageKey, data: bytes) -> StoredObject:
        """
        작은 내용을 한 번에 저장합니다.

        @param key: 저장 키
        @param data: 저장할 내용
        @returns: 저장된 파일의 정보
        """
        ...

    async def write_stream(self, key: StorageKey, chunks: AsyncIterator[bytes]) -> StoredObject:
        """
        큰 내용을 조각으로 받아 저장합니다. 끝까지 받은 뒤에만 키가 보입니다.

        @param key: 저장 키
        @param chunks: 내용의 조각
        @returns: 저장된 파일의 정보
        """
        ...

    async def append_stream(self, key: StorageKey, chunks: AsyncIterator[bytes]) -> StoredObject:
        """
        있는 파일의 끝에 조각을 덧붙입니다. 없으면 새로 만듭니다. 끊긴 내려받기를 이어받을 때 씁니다.
        중간에 끊겨도 그때까지 받은 내용은 남습니다.

        @param key: 저장 키
        @param chunks: 덧붙일 조각
        @returns: 덧붙인 뒤의 파일 정보
        """
        ...

    async def move(self, source: StorageKey, target: StorageKey) -> StoredObject:
        """
        파일의 키를 바꿉니다. 같은 키가 이미 있으면 덮어씁니다.

        @param source: 지금 키
        @param target: 새 키
        @returns: 옮긴 뒤의 파일 정보
        @raises StorageObjectNotFoundError: 지금 키가 없을 때
        """
        ...

    async def read_bytes(self, key: StorageKey) -> bytes:
        """
        내용을 한 번에 읽습니다.

        @param key: 저장 키
        @returns: 저장된 내용
        @raises StorageObjectNotFoundError: 키가 없을 때
        """
        ...

    def read_stream(self, key: StorageKey, chunk_size: int = 1024 * 1024) -> AsyncIterator[bytes]:
        """
        내용을 조각으로 읽습니다.

        @param key: 저장 키
        @param chunk_size: 조각 크기(바이트)
        @returns: 내용의 조각
        @raises StorageObjectNotFoundError: 키가 없을 때
        """
        ...

    async def stat(self, key: StorageKey) -> StoredObject | None:
        """
        저장된 파일의 정보를 읽습니다.

        @param key: 저장 키
        @returns: 파일의 정보. 없으면 None
        """
        ...

    async def delete(self, key: StorageKey) -> bool:
        """
        파일을 지웁니다.

        @param key: 저장 키
        @returns: 지운 것이 있으면 True
        """
        ...


class ListableStorage(Protocol):
    """
    종류 안의 파일을 훑을 수 있는 저장소가 더 따르는 약속. 백업처럼 통째로 다룰 때만 씁니다.
    """

    async def list_objects(self, kind: str) -> list[StoredObject]:
        """
        종류 하나에 든 파일을 모두 내줍니다.

        @param kind: 저장 종류(`STORAGE_KINDS` 가운데 하나)
        @returns: 저장 키의 순서로 놓은 파일들. 쓰는 중인 임시 파일은 들어 있지 않습니다.
        """
        ...


class LocalPathStorage(Protocol):
    """
    파일을 이 PC의 디스크에 두는 저장소가 더 따르는 약속.

    추론 서버처럼 파일의 위치를 받아야 하는 바깥 프로그램에 넘길 때만 씁니다.
    여기서 얻은 위치는 그때그때 풀어 쓰고, DB나 설정에 남기지 않습니다(규칙 6).
    """

    def local_path(self, key: StorageKey) -> Path:
        """
        저장 키를 디스크의 위치로 풉니다.

        @param key: 저장 키
        @returns: 파일의 위치. 파일이 있는지는 확인하지 않습니다.
        """
        ...


class SpaceReportingStorage(Protocol):
    """남은 공간을 알려 줄 수 있는 저장소가 더 따르는 약속. 첫 설정의 점검처럼 공간을 미리 볼 때 씁니다."""

    async def free_bytes(self) -> int:
        """
        저장소에 더 넣을 수 있는 크기를 알려 줍니다.

        @returns: 남은 공간(바이트)
        @raises OSError 저장소의 자리를 읽지 못했을 때
        """
        ...
