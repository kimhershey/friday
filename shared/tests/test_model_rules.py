"""
@file test_model_rules.py
@description 모델의 종류와 자리에 대한 규칙(대화 추론 서버에 올릴 수 있는지, 자리에 맞는지)을 시험합니다.
@module shared.tests.test_model_rules
"""

import pytest

from shared.domain.models import (
    ModelFormat,
    ModelKind,
    fits_slot_kinds,
    get_slot_definition,
    is_chat_servable,
)


@pytest.mark.parametrize(
    ("kind", "model_format", "has_base", "expected"),
    [
        (ModelKind.CHAT, ModelFormat.GGUF, False, True),
        (ModelKind.CHAT, ModelFormat.SAFETENSORS, False, False),
        # 어댑터는 바탕 모델이 정해진 GGUF 파일만 올립니다.
        (ModelKind.ADAPTER, ModelFormat.GGUF, True, True),
        (ModelKind.ADAPTER, ModelFormat.GGUF, False, False),
        (ModelKind.ADAPTER, ModelFormat.SAFETENSORS, True, False),
        (ModelKind.STT, ModelFormat.GGUF, True, False),
    ],
)
def test_chat_servable_models(
    kind: ModelKind, model_format: ModelFormat, has_base: bool, expected: bool
) -> None:
    assert is_chat_servable(kind, model_format, has_base=has_base) is expected


def test_an_adapter_fits_the_slots_that_take_chat_models() -> None:
    chat_main = get_slot_definition("chat_main").kinds
    vision = get_slot_definition("vision").kinds
    stt = get_slot_definition("stt").kinds

    assert fits_slot_kinds(ModelKind.ADAPTER, chat_main) is True
    assert fits_slot_kinds(ModelKind.ADAPTER, vision) is True
    assert fits_slot_kinds(ModelKind.ADAPTER, stt) is False
    assert fits_slot_kinds(ModelKind.CHAT, chat_main) is True
    assert fits_slot_kinds(ModelKind.STT, chat_main) is False
