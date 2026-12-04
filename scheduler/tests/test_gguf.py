"""
@file test_gguf.py
@description GGUF 머리 읽기, 파일 형식 확인과 체크섬, 프로필 고르기를 확인합니다.
@module scheduler.tests.test_gguf
"""

import hashlib
import json
import struct
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from harness.engines.profile_loader import list_profile_ids, load_profile
from scheduler.jobs.model_import.file_check import FileFormatError, inspect_file
from scheduler.jobs.model_import.gguf import GgufFormatError, read_gguf_facts
from scheduler.jobs.model_import.profile_match import choose_profile
from scheduler.tests.fakes import build_gguf
from shared.domain.models import ModelFormat
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_METADATA = {
    "general.architecture": "gemma3",
    "general.name": "Gemma 4 27B It",
    "general.basename": "gemma-4",
    "general.size_label": "27B",
    "general.license": "gemma",
    "general.file_type": 15,
    "gemma3.context_length": 131072,
    "gemma3.embedding_length": 5376,
    "tokenizer.ggml.tokens": ["<pad>", "<eos>", "안녕"],
    "tokenizer.ggml.token_type": [1, 1, 3],
    "tokenizer.ggml.add_bos_token": True,
    "tokenizer.chat_template": "{{ bos_token }}{% for message in messages %}...",
}


async def _in_chunks(data: bytes, size: int) -> AsyncIterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start : start + size]


async def _no_progress(_read_bytes: int) -> None:
    return None


@pytest.mark.parametrize("chunk_size", [1, 7, 4096])
async def test_facts_are_read_from_header_in_any_chunking(chunk_size: int) -> None:
    data = build_gguf(_METADATA, tail=b"\x00" * 64)

    facts = await read_gguf_facts(_in_chunks(data, chunk_size))

    assert facts.version == 3
    assert facts.architecture == "gemma3"
    assert facts.name == "Gemma 4 27B It"
    assert facts.basename == "gemma-4"
    assert facts.quantization == "Q4_K_M"
    assert facts.license == "gemma"
    assert facts.size_label == "27B"
    assert facts.context_length == 131072
    assert facts.has_chat_template is True
    assert facts.to_record()["context_length"] == 131072


async def test_header_reading_stops_before_the_tensors() -> None:
    consumed = 0
    header = build_gguf(_METADATA)

    async def chunks() -> AsyncIterator[bytes]:
        nonlocal consumed
        for start in range(0, len(header), 64):
            consumed += 1
            yield header[start : start + 64]
        raise AssertionError("머리 뒤까지 읽었습니다")

    facts = await read_gguf_facts(chunks())

    assert facts.architecture == "gemma3"
    assert consumed == -(-len(header) // 64)


async def test_adapter_file_is_told_apart_by_its_type() -> None:
    adapter = build_gguf({"general.type": "adapter", "general.architecture": "gemma3"})
    model = build_gguf({"general.type": "model", "general.architecture": "gemma3"})
    unmarked = build_gguf({"general.architecture": "gemma3"})

    adapter_facts = await read_gguf_facts(_in_chunks(adapter, 64))
    model_facts = await read_gguf_facts(_in_chunks(model, 64))
    unmarked_facts = await read_gguf_facts(_in_chunks(unmarked, 64))

    assert (adapter_facts.general_type, adapter_facts.is_adapter) == ("adapter", True)
    assert adapter_facts.to_record()["type"] == "adapter"
    assert model_facts.is_adapter is False
    assert (unmarked_facts.general_type, unmarked_facts.is_adapter) == (None, False)


async def test_missing_values_are_none() -> None:
    facts = await read_gguf_facts(_in_chunks(build_gguf({"general.file_type": 999}), 16))

    assert facts.architecture is None
    assert facts.quantization is None
    assert facts.context_length is None
    assert facts.has_chat_template is False


@pytest.mark.parametrize(
    "data",
    [
        b"NOPE" + b"\x00" * 32,
        b"GG",
        build_gguf({}, version=1),
        build_gguf(_METADATA)[:60],
        # 항목 수가 한도를 넘는 머리
        b"GGUF" + struct.pack("<IQQ", 3, 0, 10**9),
        # 글의 길이가 한도를 넘는 머리
        b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", 10**12),
    ],
)
async def test_broken_headers_are_refused(data: bytes) -> None:
    with pytest.raises(GgufFormatError):
        await read_gguf_facts(_in_chunks(data, 16))


async def test_inspect_gives_checksum_size_and_facts(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("models", "m1/model.gguf")
    data = build_gguf(_METADATA, tail=b"\x01" * 5000)
    await storage.write_bytes(key, data)

    facts = await inspect_file(storage, key, ModelFormat.GGUF, on_progress=_no_progress)

    assert facts.size_bytes == len(data)
    assert facts.checksum_sha256 == hashlib.sha256(data).hexdigest()
    assert facts.gguf is not None
    assert facts.gguf.quantization == "Q4_K_M"


async def test_inspect_refuses_file_of_another_format(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    key = StorageKey("models", "m1/model.gguf")
    await storage.write_bytes(key, b"this is not a model file")

    with pytest.raises(FileFormatError):
        await inspect_file(storage, key, ModelFormat.GGUF, on_progress=_no_progress)
    with pytest.raises(FileFormatError):
        await inspect_file(storage, key, ModelFormat.SAFETENSORS, on_progress=_no_progress)


async def test_inspect_accepts_safetensors_and_onnx(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    header = json.dumps({"__metadata__": {"format": "pt"}}).encode()
    safetensors = struct.pack("<Q", len(header)) + header + b"\x00" * 16
    key = StorageKey("models", "m2/model.safetensors")
    await storage.write_bytes(key, safetensors)
    onnx_key = StorageKey("models", "m3/model.onnx")
    await storage.write_bytes(onnx_key, b"\x08\x07\x12\x04test")

    facts = await inspect_file(storage, key, ModelFormat.SAFETENSORS, on_progress=_no_progress)
    onnx_facts = await inspect_file(storage, onnx_key, ModelFormat.ONNX, on_progress=_no_progress)

    assert facts.gguf is None
    assert facts.size_bytes == len(safetensors)
    assert onnx_facts.size_bytes == 8


def test_profile_is_chosen_by_family_name() -> None:
    profiles = [load_profile(profile_id) for profile_id in list_profile_ids()]

    assert choose_profile(["내 모델", "gemma-4-27b-it-Q4_K_M.gguf"], profiles) == "gemma-4"
    assert choose_profile([None, "Gemma 4 27B It", "gemma3"], profiles) == "gemma-4"
    assert choose_profile(["Qwen3.8-32B-Instruct"], profiles) == "qwen-3.8"
    assert choose_profile(["qwen_3.8_q4"], profiles) == "qwen-3.8"
    assert choose_profile(["llama-3.3-70b", None], profiles) is None
    assert choose_profile([], profiles) is None
