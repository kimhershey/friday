"""
@file test_storage.py
@description 저장 키 규칙과 로컬 파일 저장소 어댑터를 확인합니다(CMN-STORE, NF-16).
@module shared.tests.test_storage
"""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from shared.ports.data_storage import StorageObjectNotFoundError
from shared.storage.keys import InvalidStorageKeyError, StorageKey
from shared.storage.local_file_storage import LocalFileStorage


def test_key_round_trip() -> None:
    key = StorageKey.parse("models/gemma-4/model.gguf")

    assert key.kind == "models"
    assert key.name == "gemma-4/model.gguf"
    assert str(key) == "models/gemma-4/model.gguf"


@pytest.mark.parametrize(
    "text",
    [
        "models",
        "models/",
        "unknown/file.bin",
        "models/../secrets.txt",
        "models//double.bin",
        "models/C:\\Windows\\win.ini",
        "models/a\\b",
        "/etc/passwd",
        "models/.hidden",
        "models/이름.gguf",
    ],
)
def test_key_rejects_unsafe_text(text: str) -> None:
    with pytest.raises(InvalidStorageKeyError):
        StorageKey.parse(text)


async def test_write_and_read_bytes(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("exports", "2026-12/bundle.jsonl")

    stored = await storage.write_bytes(key, b"hello")

    assert stored.size_bytes == 5
    assert await storage.read_bytes(key) == b"hello"
    assert (tmp_path / "exports" / "2026-12" / "bundle.jsonl").is_file()


async def test_write_stream_and_read_stream(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("models", "big.bin")

    async def chunks() -> AsyncIterator[bytes]:
        for index in range(4):
            yield bytes([index]) * 1000

    stored = await storage.write_stream(key, chunks())
    read_back = b"".join([chunk async for chunk in storage.read_stream(key, chunk_size=700)])

    assert stored.size_bytes == 4000
    assert len(read_back) == 4000
    assert read_back[:1000] == b"\x00" * 1000


async def test_failed_stream_leaves_no_file(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("models", "broken.bin")

    async def chunks() -> AsyncIterator[bytes]:
        yield b"part"
        raise RuntimeError("올리기 중단")

    with pytest.raises(RuntimeError):
        await storage.write_stream(key, chunks())

    assert await storage.stat(key) is None
    assert list((tmp_path / ".incoming").iterdir()) == []


async def test_missing_key(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("speech", "none.wav")

    assert await storage.stat(key) is None
    assert await storage.delete(key) is False
    with pytest.raises(StorageObjectNotFoundError):
        await storage.read_bytes(key)
    with pytest.raises(StorageObjectNotFoundError):
        _ = [chunk async for chunk in storage.read_stream(key)]


async def test_delete(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("backups", "one.zip")
    await storage.write_bytes(key, b"x")

    assert await storage.delete(key) is True
    assert await storage.stat(key) is None


async def test_append_stream_keeps_what_arrived_before_a_break(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("models", "m1/model.gguf.part")

    async def broken() -> AsyncIterator[bytes]:
        yield b"first-"
        raise RuntimeError("연결 끊김")

    async def rest() -> AsyncIterator[bytes]:
        yield b"second"

    with pytest.raises(RuntimeError):
        await storage.append_stream(key, broken())
    partial = await storage.stat(key)
    stored = await storage.append_stream(key, rest())

    assert partial is not None
    assert partial.size_bytes == 6
    assert stored.size_bytes == 12
    assert await storage.read_bytes(key) == b"first-second"


async def test_move_renames_and_overwrites(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    source = StorageKey("models", "m1/model.gguf.part")
    target = StorageKey("models", "m1/model.gguf")
    await storage.write_bytes(target, b"old")
    await storage.write_bytes(source, b"new-content")

    moved = await storage.move(source, target)

    assert moved.key == target
    assert await storage.read_bytes(target) == b"new-content"
    assert await storage.stat(source) is None
    with pytest.raises(StorageObjectNotFoundError):
        await storage.move(source, target)


async def test_local_path_stays_under_root(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("models", "m1/model.gguf")
    await storage.write_bytes(key, b"x")

    path = storage.local_path(key)

    assert path.is_file()
    assert path.parts[-3:] == ("models", "m1", "model.gguf")
    assert str(path).startswith(str(tmp_path))
