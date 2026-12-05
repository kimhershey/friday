"""
@file local_file_storage.py
@description Data Storage 어댑터(CMN-STORE-01) — 이 PC의 디스크에 저장하는 구현입니다(D5).
@module shared.storage.local_file_storage
"""

import asyncio
import shutil
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from shared.ports.data_storage import (
    DataStorage,
    ListableStorage,
    LocalPathStorage,
    SpaceReportingStorage,
    StorageObjectNotFoundError,
    StoredObject,
)
from shared.storage.keys import STORAGE_KINDS, InvalidStorageKeyError, StorageKey

_TEMP_DIR_NAME = ".incoming"


class LocalFileStorage(DataStorage, LocalPathStorage, ListableStorage, SpaceReportingStorage):
    """
    루트 디렉터리 아래에 저장 키대로 파일을 두는 Data Storage.

    쓰는 동안에는 임시 파일에 받고, 끝난 뒤 한 번에 이름을 바꿔 반쯤 쓰인 파일이 보이지 않게 합니다.
    """

    def __init__(self, root: Path) -> None:
        """
        @param root: 저장 루트. 환경변수(FRIDAY_STORAGE_ROOT)에서 받은 위치
        """
        self._root = root.resolve()

    def _path_for(self, key: StorageKey) -> Path:
        """저장 키를 디스크 위치로 바꿉니다. 키 규칙이 루트 밖으로 나가는 이름을 이미 막습니다."""
        return self._root.joinpath(*key.segments)

    def _new_temp_path(self) -> Path:
        temp_dir = self._root / _TEMP_DIR_NAME
        temp_dir.mkdir(parents=True, exist_ok=True)
        return temp_dir / uuid4().hex

    def _commit(self, temp_path: Path, key: StorageKey) -> StoredObject:
        """임시 파일을 제자리로 옮기고 정보를 돌려줍니다."""
        target_path = self._path_for(key)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path.replace(target_path)
        return self._stat_path(key, target_path)

    @staticmethod
    def _stat_path(key: StorageKey, path: Path) -> StoredObject:
        file_stat = path.stat()
        return StoredObject(
            key=key,
            size_bytes=file_stat.st_size,
            modified_at=datetime.fromtimestamp(file_stat.st_mtime, tz=UTC),
        )

    async def write_bytes(self, key: StorageKey, data: bytes) -> StoredObject:
        def _write() -> StoredObject:
            temp_path = self._new_temp_path()
            try:
                temp_path.write_bytes(data)
                return self._commit(temp_path, key)
            finally:
                temp_path.unlink(missing_ok=True)

        return await asyncio.to_thread(_write)

    async def write_stream(self, key: StorageKey, chunks: AsyncIterator[bytes]) -> StoredObject:
        temp_path = await asyncio.to_thread(self._new_temp_path)
        try:
            # 조각을 받는 대로 임시 파일에 덧붙입니다.
            with temp_path.open("wb") as temp_file:
                async for chunk in chunks:
                    await asyncio.to_thread(temp_file.write, chunk)
            return await asyncio.to_thread(self._commit, temp_path, key)
        finally:
            await asyncio.to_thread(temp_path.unlink, True)

    async def append_stream(self, key: StorageKey, chunks: AsyncIterator[bytes]) -> StoredObject:
        path = self._path_for(key)
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        # 받은 만큼은 남겨야 이어받을 수 있으므로, 임시 파일을 거치지 않고 제자리에 덧붙입니다.
        with path.open("ab") as target_file:
            async for chunk in chunks:
                await asyncio.to_thread(target_file.write, chunk)
        return await asyncio.to_thread(self._stat_path, key, path)

    async def move(self, source: StorageKey, target: StorageKey) -> StoredObject:
        source_path = self._path_for(source)

        def _move() -> StoredObject:
            if not source_path.is_file():
                raise StorageObjectNotFoundError(source)
            return self._commit(source_path, target)

        return await asyncio.to_thread(_move)

    def local_path(self, key: StorageKey) -> Path:
        return self._path_for(key)

    async def read_bytes(self, key: StorageKey) -> bytes:
        path = self._path_for(key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError as error:
            raise StorageObjectNotFoundError(key) from error

    async def read_stream(
        self, key: StorageKey, chunk_size: int = 1024 * 1024
    ) -> AsyncIterator[bytes]:
        path = self._path_for(key)
        try:
            source_file = await asyncio.to_thread(path.open, "rb")
        except FileNotFoundError as error:
            raise StorageObjectNotFoundError(key) from error

        try:
            while True:
                chunk = await asyncio.to_thread(source_file.read, chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            await asyncio.to_thread(source_file.close)

    async def stat(self, key: StorageKey) -> StoredObject | None:
        path = self._path_for(key)

        def _stat() -> StoredObject | None:
            if not path.is_file():
                return None
            return self._stat_path(key, path)

        return await asyncio.to_thread(_stat)

    async def delete(self, key: StorageKey) -> bool:
        path = self._path_for(key)

        def _delete() -> bool:
            try:
                path.unlink()
            except FileNotFoundError:
                return False
            return True

        return await asyncio.to_thread(_delete)

    async def list_objects(self, kind: str) -> list[StoredObject]:
        if kind not in STORAGE_KINDS:
            raise InvalidStorageKeyError(f"등록되지 않은 저장 종류입니다: {kind}")
        kind_root = self._root / kind

        def _list() -> list[StoredObject]:
            if not kind_root.is_dir():
                return []
            objects: list[StoredObject] = []
            for path in sorted(kind_root.rglob("*")):
                if not path.is_file():
                    continue
                name = path.relative_to(kind_root).as_posix()
                try:
                    key = StorageKey(kind=kind, name=name)
                except InvalidStorageKeyError:
                    # 저장 키의 규칙에 맞지 않는 파일은 프라이데이가 둔 것이 아니므로 건너뜁니다.
                    continue
                objects.append(self._stat_path(key, path))
            return objects

        return await asyncio.to_thread(_list)

    async def free_bytes(self) -> int:
        def _free() -> int:
            # 루트를 아직 만들지 않았으면 가장 가까운 윗폴더가 놓인 디스크를 봅니다.
            place = self._root
            while not place.exists() and place != place.parent:
                place = place.parent
            return shutil.disk_usage(place).free

        return await asyncio.to_thread(_free)
