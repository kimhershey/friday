"""
@file models.py
@description 공용 낱말(CMN) — 모델 등록부의 종류, 형식, 상태와 자리의 목록입니다.
@module shared.domain.models
"""

from dataclasses import dataclass
from enum import StrEnum


class ModelKind(StrEnum):
    """모델의 종류."""

    CHAT = "chat"  # 대화(시각을 함께 받는 모델 포함)
    VISION = "vision"  # 시각 전용
    STT = "stt"  # 음성 인식
    TTS = "tts"  # 음성 합성
    WAKE_WORD = "wake_word"  # 호출어
    EMBEDDING = "embedding"  # 임베딩
    ADAPTER = "adapter"  # 외부에서 학습한 어댑터


class ModelFormat(StrEnum):
    """모델 파일의 형식."""

    GGUF = "gguf"
    SAFETENSORS = "safetensors"
    ONNX = "onnx"


class ModelStatus(StrEnum):
    """등록부에서의 상태."""

    IMPORTING = "importing"  # 가져오는 중
    VERIFYING = "verifying"  # 검증 중
    AVAILABLE = "available"  # 사용 가능
    FAILED = "failed"  # 실패
    ARCHIVED = "archived"  # 보관


class OriginKind(StrEnum):
    """모델을 어디에서 가져왔는지."""

    URL = "url"  # 주소에서 받음
    LOCAL_FILE = "local_file"  # 이 PC의 파일을 올림
    EXTERNAL_TRAINING = "external_training"  # PC 밖에서 학습한 결과물


@dataclass(frozen=True)
class SlotDefinition:
    """
    자리 하나의 정의. 서비스는 모델 이름이 아니라 자리 이름으로 추론을 요청합니다.

    @param name: 자리 이름
    @param kinds: 이 자리에 꽂을 수 있는 모델의 종류
    @param uses_gpu: GPU 메모리 예산에 넣어 셈하는지
    @param has_inference_server: 대화·시각 추론 서버(EU-08)를 따로 띄우는 자리인지
    @param shares_with: 비워 두면 함께 쓰는 자리. 그 자리의 모델을 같이 쓰므로 메모리를 더 쓰지 않습니다.
    """

    name: str
    kinds: tuple[ModelKind, ...]
    uses_gpu: bool
    has_inference_server: bool = False
    shares_with: str | None = None


SLOT_DEFINITIONS: tuple[SlotDefinition, ...] = (
    SlotDefinition("chat_main", (ModelKind.CHAT,), uses_gpu=True, has_inference_server=True),
    SlotDefinition(
        "chat_fast",
        (ModelKind.CHAT,),
        uses_gpu=True,
        has_inference_server=True,
        shares_with="chat_main",
    ),
    SlotDefinition(
        "vision", (ModelKind.CHAT, ModelKind.VISION), uses_gpu=True, shares_with="chat_main"
    ),
    SlotDefinition("stt", (ModelKind.STT,), uses_gpu=True),
    SlotDefinition("tts", (ModelKind.TTS,), uses_gpu=True),
    SlotDefinition("wake_word", (ModelKind.WAKE_WORD,), uses_gpu=False),
    SlotDefinition("embed", (ModelKind.EMBEDDING,), uses_gpu=False),
)


def get_slot_definition(name: str) -> SlotDefinition:
    """
    이름으로 자리의 정의를 찾습니다.

    @param name: 자리 이름
    @raises KeyError 없는 자리일 때
    """
    for definition in SLOT_DEFINITIONS:
        if definition.name == name:
            return definition
    raise KeyError(f"없는 자리입니다: {name}")
