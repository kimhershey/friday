"""
@file test_messages.py
@description 표준 메시지가 역할에 맞는 항목만 받고, 블록과 사용자의 말을 가르는지 확인합니다.
@module harness.tests.test_messages
"""

import pytest
from pydantic import ValidationError

from harness.messages import (
    BlockKind,
    Message,
    Role,
    Source,
    TextPart,
    ToolCall,
    assistant_message,
    tool_message,
    user_message,
)


def test_user_message_keeps_blocks_before_words() -> None:
    block = TextPart(text="시각: 21:14", block=BlockKind.SITUATION)

    message = user_message("내일 깨워 줘", source=Source.VOICE, blocks=(block,))

    assert message.text == "<situation>\n시각: 21:14\n</situation>\n내일 깨워 줘"
    assert message.plain_text == "내일 깨워 줘"


def test_event_only_message_has_no_plain_text() -> None:
    block = TextPart(text="알람이 울렸습니다", block=BlockKind.EVENT)

    message = user_message("", source=Source.SYSTEM_EVENT, blocks=(block,))

    assert message.plain_text == ""
    assert message.text == "<event>\n알람이 울렸습니다\n</event>"


def test_tool_calls_only_on_assistant() -> None:
    call = ToolCall(id="call_1", name="clock", arguments={})

    with pytest.raises(ValidationError):
        Message(role=Role.USER, tool_calls=(call,), source=Source.SCREEN)

    assert assistant_message("", tool_calls=(call,)).tool_calls == (call,)


def test_tool_message_needs_call_id() -> None:
    with pytest.raises(ValidationError):
        Message(role=Role.TOOL, parts=(TextPart(text="결과"),), source=Source.BUILTIN_TOOL)

    assert tool_message("call_1", "결과").tool_call_id == "call_1"


def test_message_survives_json_round_trip() -> None:
    call = ToolCall(id="call_1", name="clock", arguments={"zone": "Asia/Seoul"})
    message = assistant_message("확인해 볼게요.", tool_calls=(call,), reasoning="시각이 필요함")

    restored = Message.model_validate_json(message.model_dump_json())

    assert restored == message
