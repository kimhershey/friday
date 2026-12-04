"""
@file gguf.py
@description 모델 가져오기(SCH-JOBS) — GGUF 파일의 머리에서 모델의 정보(구조, 양자화, 컨텍스트 길이)를 읽습니다.
@module scheduler.jobs.model_import.gguf

파일 전체가 아니라 머리의 메타데이터만 읽습니다. 토큰 목록 같은 큰 배열은 내용을 읽지 않고 건너뜁니다.
남이 만든 파일이므로 길이 값을 그대로 믿지 않고 한도를 둡니다.
"""

import struct
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

GGUF_MAGIC = b"GGUF"

_SUPPORTED_VERSIONS = (2, 3)
_MAX_ENTRIES = 100_000
_MAX_KEY_BYTES = 1024
_MAX_STRING_BYTES = 16 * 1024 * 1024
_MAX_ARRAY_ITEMS = 50_000_000
_MAX_HEADER_BYTES = 512 * 1024 * 1024

# 값의 종류와 크기(바이트), 풀 때의 struct 형식.
_SCALARS: dict[int, tuple[int, str]] = {
    0: (1, "<B"),
    1: (1, "<b"),
    2: (2, "<H"),
    3: (2, "<h"),
    4: (4, "<I"),
    5: (4, "<i"),
    6: (4, "<f"),
    7: (1, "<?"),
    10: (8, "<Q"),
    11: (8, "<q"),
    12: (8, "<d"),
}
_TYPE_STRING = 8
_TYPE_ARRAY = 9

# general.file_type의 값과 양자화 이름(llama.cpp의 파일 종류 번호).
_FILE_TYPES: dict[int, str] = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    7: "Q8_0",
    8: "Q5_0",
    9: "Q5_1",
    10: "Q2_K",
    11: "Q3_K_S",
    12: "Q3_K_M",
    13: "Q3_K_L",
    14: "Q4_K_S",
    15: "Q4_K_M",
    16: "Q5_K_S",
    17: "Q5_K_M",
    18: "Q6_K",
    19: "IQ2_XXS",
    20: "IQ2_XS",
    21: "Q2_K_S",
    22: "IQ3_XS",
    23: "IQ3_XXS",
    24: "IQ1_S",
    25: "IQ4_NL",
    26: "IQ3_S",
    27: "IQ3_M",
    28: "IQ2_S",
    29: "IQ2_M",
    30: "IQ4_XS",
    31: "IQ1_M",
    32: "BF16",
}

_CHAT_TEMPLATE_KEY = "tokenizer.chat_template"
# 값을 간직할 키. 나머지는 읽고 버립니다.
_WANTED_KEYS = frozenset(
    {
        "general.architecture",
        "general.type",
        "general.name",
        "general.basename",
        "general.file_type",
        "general.license",
        "general.size_label",
    }
)
_CONTEXT_LENGTH_SUFFIX = ".context_length"
# 어댑터 파일의 general.type 값. llama.cpp가 어댑터를 올릴 때 이 값을 확인합니다.
GGUF_ADAPTER_TYPE = "adapter"


class GgufFormatError(Exception):
    """GGUF 파일이 아니거나 머리가 깨졌을 때의 오류."""


@dataclass(frozen=True)
class GgufFacts:
    """
    GGUF 파일의 머리에서 읽은 정보.

    @param version: GGUF 형식의 버전
    @param architecture: 모델의 구조 이름(예: gemma3)
    @param name: 모델의 이름
    @param basename: 모델 계열의 이름
    @param quantization: 양자화 이름(예: Q4_K_M). 모르는 번호면 None
    @param license: 파일에 적힌 라이선스
    @param size_label: 크기 표시(예: 27B)
    @param context_length: 모델이 받는 최대 컨텍스트 길이
    @param has_chat_template: 대화 템플릿이 들어 있는지
    @param general_type: 파일의 종류(general.type). 어댑터 파일은 "adapter"이고, 적혀 있지 않으면 None
    """

    version: int
    architecture: str | None = None
    name: str | None = None
    basename: str | None = None
    quantization: str | None = None
    license: str | None = None
    size_label: str | None = None
    context_length: int | None = None
    has_chat_template: bool = False
    general_type: str | None = None

    @property
    def is_adapter(self) -> bool:
        """바탕 모델에 얹어 쓰는 어댑터 파일인지."""
        return self.general_type == GGUF_ADAPTER_TYPE

    def to_record(self) -> dict[str, Any]:
        """등록부의 지원 기능에 남기는 요약."""
        return {
            "architecture": self.architecture,
            "type": self.general_type,
            "name": self.name,
            "basename": self.basename,
            "size_label": self.size_label,
            "context_length": self.context_length,
            "has_chat_template": self.has_chat_template,
        }


class _Reader:
    """조각으로 오는 바이트에서 정해진 길이만큼 읽거나 건너뛰는 읽개."""

    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self._chunks = chunks
        self._buffer = bytearray()
        self._consumed = 0

    async def _fill(self, size: int) -> None:
        while len(self._buffer) < size:
            try:
                chunk = await anext(self._chunks)
            except StopAsyncIteration as error:
                raise GgufFormatError("파일이 머리의 중간에서 끝났습니다") from error
            self._buffer.extend(chunk)

    def _advance(self, size: int) -> None:
        self._consumed += size
        if self._consumed > _MAX_HEADER_BYTES:
            raise GgufFormatError("머리가 너무 큽니다")

    async def read(self, size: int) -> bytes:
        """정해진 길이만큼 읽습니다."""
        self._advance(size)
        await self._fill(size)
        data = bytes(self._buffer[:size])
        del self._buffer[:size]
        return data

    async def skip(self, size: int) -> None:
        """정해진 길이만큼 읽지 않고 건너뜁니다."""
        self._advance(size)
        remaining = size
        while remaining > 0:
            if not self._buffer:
                await self._fill(1)
            taken = min(remaining, len(self._buffer))
            del self._buffer[:taken]
            remaining -= taken

    async def read_number(self, size: int, layout: str) -> Any:
        """정해진 형식의 수 하나를 읽습니다."""
        return struct.unpack(layout, await self.read(size))[0]

    async def read_length(self, limit: int, what: str) -> int:
        """길이 값을 읽고 한도를 넘지 않는지 확인합니다."""
        length = int(await self.read_number(8, "<Q"))
        if length > limit:
            raise GgufFormatError(f"{what}의 길이가 한도를 넘습니다")
        return length


async def _read_string(reader: _Reader, *, limit: int = _MAX_STRING_BYTES) -> str:
    length = await reader.read_length(limit, "글")
    return (await reader.read(length)).decode("utf-8", errors="replace")


async def _skip_value(reader: _Reader, value_type: int) -> None:
    """값 하나를 읽지 않고 건너뜁니다."""
    if value_type in _SCALARS:
        await reader.skip(_SCALARS[value_type][0])
        return
    if value_type == _TYPE_STRING:
        await reader.skip(await reader.read_length(_MAX_STRING_BYTES, "글"))
        return
    if value_type != _TYPE_ARRAY:
        raise GgufFormatError("모르는 종류의 값입니다")

    # 배열: 원소의 종류와 개수를 읽고 원소를 건너뜁니다.
    item_type = int(await reader.read_number(4, "<I"))
    count = await reader.read_length(_MAX_ARRAY_ITEMS, "배열")
    if item_type in _SCALARS:
        await reader.skip(_SCALARS[item_type][0] * count)
        return
    if item_type == _TYPE_STRING:
        for _ in range(count):
            await reader.skip(await reader.read_length(_MAX_STRING_BYTES, "글"))
        return
    # 배열 안의 배열은 메타데이터에 쓰이지 않습니다.
    raise GgufFormatError("지원하지 않는 배열입니다")


async def _read_wanted_value(reader: _Reader, value_type: int) -> Any:
    """간직할 값 하나를 읽습니다. 글과 수만 값으로 돌려주고, 나머지는 건너뛰고 None을 줍니다."""
    if value_type == _TYPE_STRING:
        return await _read_string(reader)
    if value_type in _SCALARS:
        size, layout = _SCALARS[value_type]
        return await reader.read_number(size, layout)
    await _skip_value(reader, value_type)
    return None


def _text(values: dict[str, Any], key: str) -> str | None:
    value = values.get(key)
    return value if isinstance(value, str) and value else None


async def read_gguf_facts(chunks: AsyncIterator[bytes]) -> GgufFacts:
    """
    GGUF 파일의 머리를 읽어 모델의 정보를 꺼냅니다.

    @param chunks: 파일의 처음부터 오는 조각. 머리를 다 읽으면 더 읽지 않습니다.
    @returns 머리에서 읽은 정보
    @raises GgufFormatError GGUF 파일이 아니거나 머리가 깨졌을 때
    """
    reader = _Reader(chunks)

    # 1) 표식과 버전, 항목 수를 읽습니다.
    if await reader.read(4) != GGUF_MAGIC:
        raise GgufFormatError("GGUF 파일이 아닙니다")
    version = int(await reader.read_number(4, "<I"))
    if version not in _SUPPORTED_VERSIONS:
        raise GgufFormatError(f"지원하지 않는 GGUF 버전입니다: {version}")
    await reader.skip(8)  # 텐서의 수
    entry_count = await reader.read_length(_MAX_ENTRIES, "메타데이터")

    # 2) 메타데이터를 차례로 읽으며 필요한 값만 간직합니다.
    values: dict[str, Any] = {}
    context_lengths: dict[str, int] = {}
    has_chat_template = False
    for _ in range(entry_count):
        key = await _read_string(reader, limit=_MAX_KEY_BYTES)
        value_type = int(await reader.read_number(4, "<I"))

        if key in _WANTED_KEYS:
            values[key] = await _read_wanted_value(reader, value_type)
            continue
        if key.endswith(_CONTEXT_LENGTH_SUFFIX):
            value = await _read_wanted_value(reader, value_type)
            if isinstance(value, int) and not isinstance(value, bool):
                context_lengths[key.removesuffix(_CONTEXT_LENGTH_SUFFIX)] = value
            continue
        if key == _CHAT_TEMPLATE_KEY:
            has_chat_template = True
        await _skip_value(reader, value_type)

    # 3) 읽은 값을 정리합니다.
    architecture = _text(values, "general.architecture")
    file_type = values.get("general.file_type")
    quantization = _FILE_TYPES.get(file_type) if isinstance(file_type, int) else None
    context_length = context_lengths.get(architecture) if architecture is not None else None
    return GgufFacts(
        version=version,
        architecture=architecture,
        name=_text(values, "general.name"),
        basename=_text(values, "general.basename"),
        quantization=quantization,
        license=_text(values, "general.license"),
        size_label=_text(values, "general.size_label"),
        general_type=_text(values, "general.type"),
        context_length=context_length,
        has_chat_template=has_chat_template,
    )
