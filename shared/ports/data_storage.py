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
