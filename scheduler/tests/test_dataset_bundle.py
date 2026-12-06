"""
@file test_dataset_bundle.py
@description 학습 데이터 묶음의 줄을 만드는 계산을 확인합니다: 가리기, 대화 전체 형식, 실행 기록의 단계, 질문의 분류.
@module scheduler.tests.test_dataset_bundle
"""

import json
import uuid
from datetime import UTC, datetime

from harness.engines.ports import ToolDefinition
from harness.engines.profile import GenerationDefaults
from harness.loop.modes import ExecutionMode
from harness.loop.trace import (
    ModelCallTrace,
    ToolCallTrace,
    TurnInputRecord,
    TurnOutcome,
    TurnTrace,
)
from harness.messages import (
    SENSITIVE_RESULT_PLACEHOLDER,
    ImagePart,
    Message,
    MessageMeta,
    ToolCall,
    assistant_message,
    system_message,
    tool_message,
    user_message,
)
from scheduler.jobs.dataset_export.bundle import (
    IMAGE_PLACEHOLDER,
    TurnMaterial,
    build_criteria,
    build_manifest,
    build_sample,
    bundle_checksum,
    classify_query,
    conversation_line,
    parse_messages,
    sft_line,
    trace_values,
)
from shared.db.repositories.export_read_repository import ConfirmedPair, TurnRun
from shared.domain.feedback import pair_hash
from shared.privacy.scan import MaskKind, PrivacyScanner

_STARTED = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
_SCANNER = PrivacyScanner()


def _pair(
    question: str = "오늘 일정 알려 줘",
    answer: str = "오후 3시에 회의가 있습니다.",
    *,
    corrected: str | None = None,
    score: float = 1.0,
    message_id: uuid.UUID | None = None,
    tool_name: str | None = None,
    tool_arguments: dict[str, object] | None = None,
) -> ConfirmedPair:
    return ConfirmedPair(
        sample_id=uuid.uuid4(),
        message_id=message_id or uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        turn_index=2,
        question=question,
        answer=answer,
        corrected_text=corrected,
        score=score,
        answered_at=_STARTED,
        corrected_tool_name=tool_name,
        corrected_tool_arguments=tool_arguments,
    )


def _run(*, model_calls: int = 1, tools: tuple[ToolCallTrace, ...] = ()) -> TurnRun:
    trace = TurnTrace(
        turn_id="turn-1",
        slot="chat",
        spec_label="screen_chat@1",
        profile_id="gemma-4",
        mode=ExecutionMode.SCREEN_CHAT,
        started_at=_STARTED,
        duration_ms=2500,
        model_calls=tuple(
            ModelCallTrace(index=index, prompt_tokens=100, completion_tokens=20, total_ms=1000)
            for index in range(model_calls)
        ),
        tool_calls=tools,
        outcome=TurnOutcome.COMPLETED,
    )
    return TurnRun(
        turn_id="turn-1",
        spec_label="screen_chat@1",
        profile_id="gemma-4",
        slot="chat",
        mode="screen_chat",
        started_at=_STARTED,
        duration_ms=2500,
        trace=trace.model_dump(mode="json"),
        input_key=None,
    )


def _with_ids(messages: list[Message]) -> tuple[tuple[uuid.UUID, Message], ...]:
    return tuple((uuid.uuid4(), message) for message in messages)


def test_classify_query_follows_the_openjarvis_rules() -> None:
    assert classify_query("`ls` 명령이 뭐야") == "code"
    assert classify_query("def add(a, b) 설명해 줘") == "code"
    assert classify_query("please solve this") == "math"
    assert classify_query("안녕") == "short"
    assert classify_query("가" * 501) == "long"
    assert classify_query("가" * 100) == "general"


def test_sample_holds_the_pair_and_matches_the_sft_names() -> None:
    sample = build_sample(TurnMaterial(pair=_pair(), run=_run()), _SCANNER)

    assert sample is not None
    assert sft_line(sample) == {
        "input": "오늘 일정 알려 줘",
        "output": "오후 3시에 회의가 있습니다.",
        "query_class": "short",
        "model": "gemma-4",
        "feedback": 1.0,
    }
    assert sample.pair_hash == pair_hash("오늘 일정 알려 줘", "오후 3시에 회의가 있습니다.")
    assert sample.mask_count == 0


def test_corrected_text_is_the_output() -> None:
    pair = _pair(answer="틀린 답", corrected="고친 답")

    sample = build_sample(TurnMaterial(pair=pair), _SCANNER)

    assert sample is not None
    assert sample.output == "고친 답"
    assert sample.metadata["corrected"] is True
    assert sample.messages[-1] == {"role": "assistant", "content": "고친 답"}


def test_the_correct_tool_call_goes_into_the_conversation_line_and_metadata() -> None:
    pair = _pair(
        "민수에게 메일 보내 줘",
        "보낼 수 없습니다.",
        corrected="메일을 보냈습니다.",
        tool_name="send_mail",
        tool_arguments={"to": "minsu@example.co.kr", "count": 1},
    )

    sample = build_sample(TurnMaterial(pair=pair), _SCANNER)

    assert sample is not None
    # 인자에 든 개인정보는 가리고, 글이 아닌 값은 그대로 둡니다.
    expected = {"name": "send_mail", "arguments": {"to": "[이메일 가림]", "count": 1}}
    assert sample.corrected_tool_call == expected
    assert sample.metadata["corrected_tool_call"] == expected
    assert conversation_line(sample)["corrected_tool_call"] == expected
    assert json.loads(trace_values(sample)[12])["corrected_tool_call"] == expected
    assert sample.extra_mask_count == 1


def test_no_tool_is_written_as_a_call_without_a_name() -> None:
    pair = _pair(answer="검색해 보니 안녕하세요", corrected="안녕하세요", tool_name="none")

    sample = build_sample(TurnMaterial(pair=pair), _SCANNER)

    assert sample is not None
    assert conversation_line(sample)["corrected_tool_call"] == {"name": None, "arguments": {}}


def test_samples_without_a_correct_tool_call_keep_the_old_line_shape() -> None:
    sample = build_sample(TurnMaterial(pair=_pair(answer="틀린 답", corrected="고친 답")), _SCANNER)

    assert sample is not None
    assert "corrected_tool_call" not in conversation_line(sample)
    assert "corrected_tool_call" not in sample.metadata


def test_personal_data_is_masked_everywhere() -> None:
    pair = _pair("내 번호는 010-1234-5678이야", "네, a@b.co.kr로 보내겠습니다.")
    scanner = PrivacyScanner(["비밀 계획"])
    answer_id = pair.message_id
    turn = (
        (uuid.uuid4(), user_message("내 번호는 010-1234-5678이야")),
        (
            uuid.uuid4(),
            assistant_message(
                "", tool_calls=(ToolCall(id="c1", name="send", arguments={"to": "a@b.co.kr"}),)
            ),
        ),
        (uuid.uuid4(), tool_message("c1", "비밀 계획을 보냈습니다")),
        (answer_id, assistant_message("네, a@b.co.kr로 보내겠습니다.")),
    )

    sample = build_sample(TurnMaterial(pair=pair, turn_messages=turn), scanner)

    assert sample is not None
    assert "010-1234-5678" not in sample.query
    assert "a@b.co.kr" not in sample.output
    masked = {kind: count for kind, count in sample.mask_counts.items() if count}
    assert masked == {MaskKind.PHONE: 1, MaskKind.EMAIL: 1}
    assert sample.mask_count == 2
    # 대화 전체 형식과 실행 기록의 단계에도 원문이 남지 않습니다.
    dumped = json.dumps([list(sample.messages), [step.input for step in sample.steps]])
    dumped += json.dumps([step.output for step in sample.steps], ensure_ascii=False)
    for secret in ("010-1234-5678", "a@b.co.kr", "비밀 계획"):
        assert secret not in dumped
        assert secret not in json.dumps(list(sample.messages), ensure_ascii=False)
    assert sample.extra_mask_count >= 3


def test_low_score_and_empty_samples_are_left_out() -> None:
    assert build_sample(TurnMaterial(pair=_pair(score=0.5)), _SCANNER) is None
    assert build_sample(TurnMaterial(pair=_pair(question="   ")), _SCANNER) is None
    assert build_sample(TurnMaterial(pair=_pair(answer="")), _SCANNER) is None


def test_full_input_gives_system_history_and_tools() -> None:
    pair = _pair()
    record = TurnInputRecord(
        turn_id="turn-1",
        conversation_id=str(pair.conversation_id),
        turn_index=2,
        messages=(
            system_message("너는 프라이데이다."),
            user_message("안녕"),
            assistant_message("안녕하세요."),
            user_message("오늘 일정 알려 줘"),
        ),
        tools=(ToolDefinition(name="get_time", description="지금 시각"),),
        generation=GenerationDefaults(),
    )

    sample = build_sample(TurnMaterial(pair=pair, run=_run(), input_record=record), _SCANNER)

    assert sample is not None
    line = conversation_line(sample)
    assert [message["role"] for message in line["messages"]] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert line["messages"][-1]["content"] == "오후 3시에 회의가 있습니다."
    assert line["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "get_time",
                "description": "지금 시각",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    assert sample.has_full_input is True


def test_without_full_input_only_the_turn_is_used() -> None:
    pair = _pair()
    turn = (
        (uuid.uuid4(), user_message("오늘 일정 알려 줘")),
        (
            uuid.uuid4(),
            assistant_message(
                "", tool_calls=(ToolCall(id="c1", name="list_events", arguments={"day": "오늘"}),)
            ),
        ),
        (uuid.uuid4(), tool_message("c1", "15:00 회의")),
        (pair.message_id, assistant_message("오후 3시에 회의가 있습니다.")),
    )

    sample = build_sample(TurnMaterial(pair=pair, turn_messages=turn), _SCANNER)

    assert sample is not None
    assert sample.has_full_input is False
    assert sample.tools == ()
    assert list(sample.messages) == [
        {"role": "user", "content": "오늘 일정 알려 줘"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "list_events", "arguments": '{"day": "오늘"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "15:00 회의"},
        {"role": "assistant", "content": "오후 3시에 회의가 있습니다."},
    ]


def test_steps_follow_the_turn_in_openjarvis_shapes() -> None:
    pair = _pair()
    turn = (
        (uuid.uuid4(), user_message("오늘 일정 알려 줘")),
        (
            uuid.uuid4(),
            assistant_message(
                "", tool_calls=(ToolCall(id="c1", name="list_events", arguments={"day": "오늘"}),)
            ),
        ),
        (uuid.uuid4(), tool_message("c1", "15:00 회의")),
        (pair.message_id, assistant_message("오후 3시에 회의가 있습니다.")),
    )
    run = _run(model_calls=2, tools=(ToolCallTrace(name="list_events", duration_ms=500),))

    sample = build_sample(TurnMaterial(pair=pair, run=run, turn_messages=turn), _SCANNER)

    assert sample is not None
    assert [step.step_type for step in sample.steps] == [
        "generate",
        "tool_call",
        "generate",
        "respond",
    ]
    generate, tool, _, respond = sample.steps
    assert generate.input == {"model": "gemma-4"}
    assert generate.output == {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
        "tokens": 120,
    }
    assert tool.input == {"tool": "list_events", "arguments": {"day": "오늘"}}
    assert tool.output == {"success": True, "result": "15:00 회의"}
    assert tool.timestamp == _STARTED.timestamp() + 1.0
    assert respond.output == {"content": "오후 3시에 회의가 있습니다."}
    assert respond.timestamp == _STARTED.timestamp() + 2.5
    assert sample.total_tokens == 240

    values = trace_values(sample)
    assert values[0] == sample.sample_id.hex
    assert values[2] == "friday"
    assert values[6] == "success"
    assert values[11] == 2.5
    assert json.loads(values[12])["spec_label"] == "screen_chat@1"


def _clipboard_turn(pair: ConfirmedPair) -> tuple[tuple[uuid.UUID, Message], ...]:
    """클립보드를 읽은 턴. 도구의 결과에 민감하다는 표시가 붙어 있습니다."""
    call = ToolCall(id="c1", name="read_clipboard", arguments={})
    return (
        (uuid.uuid4(), user_message("복사한 거 요약해 줘")),
        (uuid.uuid4(), assistant_message("", tool_calls=(call,))),
        (uuid.uuid4(), tool_message("c1", "통장 메모: 월세 날", meta=MessageMeta(sensitive=True))),
        (pair.message_id, assistant_message("월세 날에 관한 메모입니다.")),
    )


def test_sensitive_tool_results_are_left_out_of_every_file() -> None:
    pair = _pair("복사한 거 요약해 줘", "월세 날에 관한 메모입니다.")
    turn = _clipboard_turn(pair)
    record = TurnInputRecord(
        turn_id="turn-1",
        messages=tuple(message for _, message in turn[:3]),
        generation=GenerationDefaults(),
    )

    for material in (
        TurnMaterial(pair=pair, run=_run(model_calls=2), turn_messages=turn),
        TurnMaterial(pair=pair, run=_run(model_calls=2), turn_messages=turn, input_record=record),
    ):
        sample = build_sample(material, _SCANNER)

        assert sample is not None
        dumped = json.dumps(
            [conversation_line(sample), [step.output for step in sample.steps]], ensure_ascii=False
        )
        assert "통장 메모" not in dumped
        # 도구를 부른 사실과 그 자리는 남습니다.
        assert sample.messages[2] == {
            "role": "tool",
            "tool_call_id": "c1",
            "content": SENSITIVE_RESULT_PLACEHOLDER,
        }
        assert sample.steps[1].input["tool"] == "read_clipboard"
        assert sample.steps[1].output["result"] == SENSITIVE_RESULT_PLACEHOLDER


def test_sensitive_tool_results_stay_when_the_user_turned_the_switch_off() -> None:
    pair = _pair("복사한 거 요약해 줘", "월세 날에 관한 메모입니다.")
    material = TurnMaterial(pair=pair, run=_run(model_calls=2), turn_messages=_clipboard_turn(pair))

    sample = build_sample(material, _SCANNER, exclude_sensitive=False)

    assert sample is not None
    assert sample.messages[2]["content"] == "통장 메모: 월세 날"
    assert sample.steps[1].output["result"] == "통장 메모: 월세 날"
    assert build_criteria(0, exclude_sensitive=False)["sensitive_tool_results"] == "included"
    assert build_criteria(0)["sensitive_tool_results"] == "excluded"


def test_failed_tool_is_marked_unsuccessful() -> None:
    pair = _pair()
    turn = (
        (uuid.uuid4(), user_message("오늘 일정 알려 줘")),
        (uuid.uuid4(), assistant_message("", tool_calls=(ToolCall(id="c1", name="list_events"),))),
        (uuid.uuid4(), tool_message("c1", "실패")),
        (pair.message_id, assistant_message("오후 3시에 회의가 있습니다.")),
    )
    run = _run(tools=(ToolCallTrace(name="list_events", duration_ms=10, is_error=True),))

    sample = build_sample(TurnMaterial(pair=pair, run=run, turn_messages=turn), _SCANNER)

    assert sample is not None
    assert sample.steps[1].output["success"] is False


def test_images_are_replaced_by_a_placeholder() -> None:
    pair = _pair()
    turn = _with_ids(
        [user_message("이 화면 뭐야", images=(ImagePart(storage_key="captures/screen/0001.png"),))]
    )

    sample = build_sample(TurnMaterial(pair=pair, turn_messages=turn), _SCANNER)

    assert sample is not None
    assert IMAGE_PLACEHOLDER in sample.messages[0]["content"]
    assert "captures/" not in json.dumps(list(sample.messages))


def test_unreadable_stored_messages_are_skipped() -> None:
    good = user_message("안녕").model_dump(mode="json")

    parsed = parse_messages([(uuid.uuid4(), good), (uuid.uuid4(), {"role": "nobody"})])

    assert len(parsed) == 1
    assert parsed[0][1].plain_text == "안녕"


def test_bundle_checksum_covers_only_the_data_files_in_name_order() -> None:
    files = [
        {"name": "traces.db", "size_bytes": 10, "sha256": "a" * 64},
        {"name": "sft_pairs.jsonl", "size_bytes": 5, "sha256": "b" * 64},
        {"name": "conversations.jsonl", "size_bytes": 7, "sha256": "c" * 64},
    ]
    with_manifest = [*reversed(files), {"name": "manifest.json", "size_bytes": 1, "sha256": "d"}]

    assert bundle_checksum(files) == bundle_checksum(with_manifest)
    changed = [{**files[0], "sha256": "e" * 64}, *files[1:]]
    assert bundle_checksum(files) != bundle_checksum(changed)


def test_manifest_records_criteria_counts_and_checksum() -> None:
    files = [{"name": "traces.db", "size_bytes": 10, "sha256": "a" * 64}]
    criteria = build_criteria(2)

    manifest = build_manifest(
        version=4,
        created_at=_STARTED,
        criteria=criteria,
        sample_count=3,
        skipped={"duplicate": 1},
        mask_counts={"phone": 2, "email": 1},
        extra_mask_count=5,
        full_input_count=2,
        files=files,
    )

    assert manifest["format"] == "openjarvis-1.0.4"
    assert manifest["version"] == 4
    assert manifest["criteria"]["min_feedback"] == 0.7
    assert manifest["criteria"]["masked_phrase_count"] == 2
    assert manifest["sample_count"] == 3
    assert manifest["mask_count"] == 3
    assert manifest["skipped"] == {"duplicate": 1}
    assert manifest["checksum"] == bundle_checksum(files)
