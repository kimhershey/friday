"""
@file file_check.py
@description 모델 가져오기(SCH-JOBS) — 받은 파일의 형식을 확인하고 체크섬을 계산합니다.
@module scheduler.jobs.model_import.file_check
"""

import hashlib
import json
import struct
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from scheduler.jobs.model_import.gguf import GgufFacts, GgufFormatError, read_gguf_facts
from shared.domain.models import ModelFormat
from shared.ports.data_storage import DataStorage
from shared.storage.keys import StorageKey

_SAFETENSORS_MAX_HEADER_BYTES = 100 * 1024 * 1024
_PROGRESS_EVERY_CHUNKS = 64

ProgressCallback = Callable[[int], Awaitable[None]]


class FileFormatError(Exception):
    """파일이 적어 낸 형식과 다를 때의 오류."""


@dataclass(frozen=True)
class FileFacts:
    """
    받은 파일을 확인한 결과.

    @param size_bytes: 크기(바이트)
    @param checksum_sha256: SHA-256 체크섬(16진 글)
    @param gguf: GGUF 파일일 때 머리에서 읽은 정보
    """

    size_bytes: int
    checksum_sha256: str
    gguf: GgufFacts | None


async def _check_safetensors(storage: DataStorage, key: StorageKey) -> None:
    """safetensors 파일의 머리(길이 8바이트와 JSON)를 확인합니다."""
    head = bytearray()
    async for chunk in storage.read_stream(key, chunk_size=64 * 1024):
        head.extend(chunk)
        break
    if len(head) < 9:
        raise FileFormatError("safetensors 파일이 아닙니다")

    header_length = struct.unpack("<Q", bytes(head[:8]))[0]
    looks_like_json = head[8:9] == b"{"
    if not looks_like_json or not 2 <= header_length <= _SAFETENSORS_MAX_HEADER_BYTES:
        raise FileFormatError("safetensors 파일이 아닙니다")

    # 머리가 첫 조각 안에 다 들어 있으면 JSON인지까지 봅니다.
    if len(head) >= 8 + header_length:
        try:
            json.loads(bytes(head[8 : 8 + header_length]))
        except ValueError as error:
            raise FileFormatError("safetensors 파일의 머리가 깨졌습니다") from error


async def read_format_facts(
    storage: DataStorage, key: StorageKey, model_format: ModelFormat
) -> GgufFacts | None:
    """
    파일이 적어 낸 형식이 맞는지 확인하고, GGUF면 머리의 정보를 읽습니다.

    @param storage: Data Storage 어댑터
    @param key: 파일의 저장 키
    @param model_format: 가져올 때 적어 낸 형식
    @returns GGUF 파일의 정보. 다른 형식이면 None
    @raises FileFormatError 형식이 다를 때
    """
    if model_format is ModelFormat.GGUF:
        try:
            return await read_gguf_facts(storage.read_stream(key))
        except GgufFormatError as error:
            raise FileFormatError(str(error)) from error
    if model_format is ModelFormat.SAFETENSORS:
        await _check_safetensors(storage, key)
    # ONNX는 머리에 정해진 표식이 없어 여기서는 가리지 못합니다. 엔진이 올릴 때 드러납니다.
    return None


async def inspect_file(
    storage: DataStorage,
    key: StorageKey,
    model_format: ModelFormat,
    *,
    on_progress: ProgressCallback,
) -> FileFacts:
    """
    받은 파일의 형식을 확인하고 체크섬과 크기를 구합니다.

    @param storage: Data Storage 어댑터
    @param key: 파일의 저장 키
    @param model_format: 가져올 때 적어 낸 형식
    @param on_progress: 읽은 양(바이트)을 알리는 함수. 취소 요청이 있으면 여기서 멈춥니다.
    @returns 크기, 체크섬, GGUF 정보
    @raises FileFormatError 형식이 다를 때
    """
    gguf = await read_format_facts(storage, key, model_format)

    # 파일 전체를 한 번 읽어 체크섬을 계산합니다.
    digest = hashlib.sha256()
    size_bytes = 0
    chunk_count = 0
    async for chunk in storage.read_stream(key):
        digest.update(chunk)
        size_bytes += len(chunk)
        chunk_count += 1
        if chunk_count % _PROGRESS_EVERY_CHUNKS == 0:
            await on_progress(size_bytes)

    return FileFacts(size_bytes=size_bytes, checksum_sha256=digest.hexdigest(), gguf=gguf)
