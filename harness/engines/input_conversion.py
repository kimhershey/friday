"""
@file input_conversion.py
@description 엔진 어댑터(HRN-ENG-05) — 표준 메시지를 프로필의 입력 규격에 맞춘 요청 메시지로 바꿉니다.
@module harness.engines.input_conversion

여기서 하는 일: 추론 내용 빼기, 믿지 않는 글의 특수 토큰 문자열 무력화, 도구 결과의 역할 맞추기,
system 메시지를 첫 user 앞에 합치기, 역할이 번갈아 오게 이어 붙이기, 이미지 넣기.
바뀐 결과는 OpenAI 방식의 대화 메시지이고, 모델의 글자열로 바꾸는 일은 엔진의 템플릿이 합니다.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from harness.engines.errors import UnsupportedInputError
from harness.engines.profile import ModelProfile, RoleOrder, SystemRoleMode, ToolResultRole
from harness.messages import ImagePart, Message, Role, TextPart, Trust, render_text_part

WireMessage = dict[str, Any]

_PARAGRAPH_BREAK = "\n\n"
_TOOL_RESULT_OPEN = "<tool_result>"
_TOOL_RESULT_CLOSE = "</tool_result>"


def neutralize_special_strings(text: str, special_strings: Sequence[str]) -> str:
    """
    글 안의 특수 토큰 문자열을 토큰으로 읽히지 않는 글로 바꿉니다.

    첫 글자 뒤에 빈칸을 넣어 모양은 알아볼 수 있게 두고, 엔진이 특수 토큰으로 읽는 것만 막습니다.

    @param text: 외부에서 온 글
    @param special_strings: 프로필이 적어 둔 특수 토큰 문자열
    """
    result = text
    # 긴 문자열부터 바꿔야 짧은 문자열이 긴 문자열의 일부를 먼저 건드리지 않습니다.
    for special in sorted(special_strings, key=len, reverse=True):
        if len(special) < 2:
            continue
        result = result.replace(special, f"{special[0]} {special[1:]}")
    return result


def _message_text(message: Message, profile: ModelProfile) -> str:
    """메시지의 글을 모읍니다. 믿지 않는 글은 특수 토큰 문자열을 무력화합니다."""
    texts = [render_text_part(part) for part in message.parts if isinstance(part, TextPart)]
    text = "\n".join(texts)
    if message.trust is Trust.UNTRUSTED:
        return neutralize_special_strings(text, profile.neutralize)
    return text


def _image_parts(
    images: Sequence[ImagePart], profile: ModelProfile, image_urls: Mapping[str, str]
) -> list[dict[str, Any]]:
    """이미지 조각을 엔진에 넘길 모양으로 바꿉니다."""
    if not profile.supports_images:
        raise UnsupportedInputError(f"{profile.id} 프로필은 이미지를 받지 않습니다")
    if len(images) > profile.image.max_images:
        raise UnsupportedInputError(
            f"이미지는 한 번에 {profile.image.max_images}장까지 넘길 수 있습니다"
        )

    parts: list[dict[str, Any]] = []
    for image in images:
        url = image_urls.get(image.storage_key)
        if url is None:
            raise UnsupportedInputError(f"이미지를 읽어 오지 않았습니다: {image.storage_key}")
        parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts


def _convert_one(
    message: Message, profile: ModelProfile, image_urls: Mapping[str, str]
) -> WireMessage:
    """표준 메시지 하나를 요청 메시지 하나로 바꿉니다."""
    text = _message_text(message, profile)

    # 도구 결과: 프로필이 tool 역할을 받지 않으면 user 역할의 블록으로 넘깁니다.
    if message.role is Role.TOOL:
        if profile.tool_result_role is ToolResultRole.TOOL:
            return {"role": "tool", "tool_call_id": message.tool_call_id, "content": text}
        return {"role": "user", "content": f"{_TOOL_RESULT_OPEN}\n{text}\n{_TOOL_RESULT_CLOSE}"}

    # 모델의 답: 추론 내용은 다음 입력에 넣지 않습니다.
    if message.role is Role.ASSISTANT:
        wire: WireMessage = {"role": "assistant", "content": text}
        if message.tool_calls:
            wire["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                }
                for call in message.tool_calls
            ]
        return wire

    # user 메시지에 이미지가 있으면 내용이 조각 목록이 됩니다.
    images = message.images
    if images:
        content: list[dict[str, Any]] = _image_parts(images, profile, image_urls)
        if text:
            content.append({"type": "text", "text": text})
        return {"role": message.role.value, "content": content}

    return {"role": message.role.value, "content": text}


def _prepend_text(wire: WireMessage, prefix: str) -> WireMessage:
    """요청 메시지의 내용 앞에 글을 붙인 새 메시지를 만듭니다."""
    content = wire["content"]
    if isinstance(content, str):
        joined = f"{prefix}{_PARAGRAPH_BREAK}{content}" if content else prefix
        return {**wire, "content": joined}
    return {**wire, "content": [{"type": "text", "text": prefix}, *content]}


def _merge_system_into_first_user(wires: list[WireMessage]) -> list[WireMessage]:
    """system 메시지를 지우고 그 글을 첫 user 메시지 앞에 합칩니다."""
    system_texts = [wire["content"] for wire in wires if wire["role"] == "system"]
    rest = [wire for wire in wires if wire["role"] != "system"]
    if not system_texts:
        return rest

    prefix = _PARAGRAPH_BREAK.join(system_texts)
    for index, wire in enumerate(rest):
        if wire["role"] == "user":
            rest[index] = _prepend_text(wire, prefix)
            return rest

    # user 메시지가 하나도 없으면 system의 글이 첫 user 메시지가 됩니다.
    return [{"role": "user", "content": prefix}, *rest]


def _can_merge(previous: WireMessage, current: WireMessage) -> bool:
    """이웃한 두 메시지를 하나로 이어 붙여도 되는지 봅니다."""
    if previous["role"] != current["role"] or current["role"] not in {"user", "assistant"}:
        return False
    if "tool_calls" in previous or "tool_calls" in current:
        return False
    return isinstance(previous["content"], str) and isinstance(current["content"], str)


def _enforce_alternation(wires: list[WireMessage]) -> list[WireMessage]:
    """같은 역할이 이어지면 한 메시지로 이어 붙여 user와 assistant가 번갈아 오게 합니다."""
    merged: list[WireMessage] = []
    for wire in wires:
        if merged and _can_merge(merged[-1], wire):
            previous = merged[-1]
            joined = _PARAGRAPH_BREAK.join(
                text for text in (previous["content"], wire["content"]) if text
            )
            merged[-1] = {**previous, "content": joined}
            continue
        merged.append(wire)
    return merged


def convert_messages(
    messages: Sequence[Message],
    profile: ModelProfile,
    image_urls: Mapping[str, str] | None = None,
) -> list[WireMessage]:
    """
    표준 메시지를 프로필의 입력 규격에 맞춘 요청 메시지로 바꿉니다.

    @param messages: 표준 메시지
    @param profile: 모델 프로필
    @param image_urls: 이미지의 저장 키와 엔진에 넘길 데이터 주소
    @returns OpenAI 방식의 대화 메시지 목록
    """
    urls = image_urls if image_urls is not None else {}
    wires = [_convert_one(message, profile, urls) for message in messages]

    if profile.system_role is SystemRoleMode.MERGE_INTO_FIRST_USER:
        wires = _merge_system_into_first_user(wires)
    if profile.role_order is RoleOrder.STRICT:
        wires = _enforce_alternation(wires)
    return wires
