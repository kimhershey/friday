"""
@file bundle.py
@description 학습 데이터 묶음 만들기(SCH-JOBS) — 표본 하나를 묶음의 파일에 들어갈 줄로 바꾸는 계산입니다(TR-06, TR-12).
@module scheduler.jobs.dataset_export.bundle

여기는 계산만 합니다. DB와 파일은 처리기가 다룹니다. 줄의 모양은 OpenJarvis 1.0.4의 학습기가
읽는 것과 같게 맞춥니다: 입력과 출력의 쌍은 `learning/training/data.py`의 `extract_sft_pairs`,
질문의 분류는 `learning/routing/_utils.py`의 `classify_query`, 실행 기록의 단계는 `traces/collector.py`.
글은 모두 개인정보 검사를 거쳐 가린 뒤에 담습니다.
"""

import hashlib
import json
import re
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from harness.loop.trace import TurnInputRecord, TurnTrace
from harness.messages import Message, Role, TextPart, hide_sensitive_results, render_text_part
from shared.db.repositories.export_read_repository import ConfirmedPair, TurnRun
from shared.domain.datasets import DATASET_DATA_FILES, EXPORT_FORMAT
from shared.domain.feedback import NO_TOOL_NAME, SCORE_HIGH_FROM, pair_hash
from shared.privacy.scan import MaskKind, PrivacyScanner

# 실행 기록에 적는 에이전트의 이름
AGENT_NAME = "friday"
# 그림은 묶음에 담지 않고 자리만 표시합니다.
IMAGE_PLACEHOLDER = "[이미지]"

_OUTCOME_SUCCESS = "success"
_STEP_GENERATE = "generate"
_STEP_TOOL_CALL = "tool_call"
_STEP_RESPOND = "respond"
_MILLISECONDS = 1000.0

# OpenJarvis의 classify_query와 같은 규칙
_CODE_PATTERN = re.compile(r"```|`[^`]+`|\bdef\s|\bclass\s|\bimport\s|\bfunction\s", re.IGNORECASE)
_MATH_PATTERN = re.compile(
    r"\bsolve\b|\bintegral\b|\bequation\b|\bcalculate\b|\bcompute\b", re.IGNORECASE
)
_SHORT_BELOW = 50
_LONG_ABOVE = 500


def classify_query(query: str) -> str:
    """
    질문을 code, math, short, long, general 가운데 하나로 가릅니다. OpenJarvis와 같은 규칙입니다.

    @param query: 사용자의 말
    @returns: 분류의 이름
    """
    if _CODE_PATTERN.search(query):
        return "code"
    if _MATH_PATTERN.search(query):
        return "math"
    if len(query) < _SHORT_BELOW:
        return "short"
    if len(query) > _LONG_ABOVE:
        return "long"
    return "general"


class Masker:
    """
    글을 가리며 가린 곳의 수를 종류별로 셉니다.

    @param scanner: 개인정보 검사기
    """

    def __init__(self, scanner: PrivacyScanner) -> None:
        self._scanner = scanner
        self.counts: Counter[MaskKind] = Counter()

    def text(self, value: str) -> str:
        """글 하나를 가립니다."""
        if not value:
            return value
        result = self._scanner.scan(value)
        self.counts.update(result.counts)
        return result.text

    def json(self, value: Any) -> Any:
        """JSON 값을 돌며 글마다 가립니다. 이름(키)은 그대로 둡니다."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.json(item) for item in value]
        if isinstance(value, dict):
            return {key: self.json(item) for key, item in value.items()}
        return value


@dataclass(frozen=True)
class TurnMaterial:
    """
    표본 하나를 묶음의 줄로 바꿀 때 쓰는 재료.

    @param pair: 확정한 표본의 질문과 답
    @param run: 턴의 실행 기록. 남아 있지 않으면 None
    @param turn_messages: 그 턴의 메시지(순서대로)의 번호와 표준 메시지
    @param input_record: 모델에 넣은 입력의 전문. 남아 있지 않으면 None
    """

    pair: ConfirmedPair
    run: TurnRun | None = None
    turn_messages: tuple[tuple[uuid.UUID, Message], ...] = ()
    input_record: TurnInputRecord | None = None


@dataclass(frozen=True)
class StepLine:
    """실행 기록의 단계 하나(trace_steps의 한 줄)."""

    step_type: str
    timestamp: float
    duration_seconds: float
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BundleSample:
    """
    묶음에 들어갈 표본 하나. 글은 모두 가린 뒤의 것입니다.

    @param query: 질문
    @param output: 답(고친 답이 있으면 고친 글)
    @param feedback: 표본의 점수
    @param model: 답한 모델의 프로필 이름
    @param pair_hash: 가린 뒤의 질문과 답의 해시
    @param mask_counts: 질문과 답에서 가린 곳의 수(종류별)
    @param extra_mask_count: 대화 전체 형식에서 질문과 답 밖의 글(지시문, 지난 대화, 도구 결과)을 가린 곳의 수
    @param messages: 대화 전체 형식의 메시지(마지막은 답)
    @param tools: 모델에 알려 준 도구 정의
    @param steps: 실행 기록의 단계
    @param has_full_input: 입력의 전문이 남아 있어 지시문과 지난 대화까지 담았는지
    @param corrected_tool_call: 고친 답과 함께 남긴 올바른 도구 호출(TR-09). 남기지 않았으면 None
    """

    sample_id: uuid.UUID
    message_id: uuid.UUID
    query: str
    output: str
    feedback: float
    model: str
    pair_hash: str
    mask_counts: Mapping[MaskKind, int]
    extra_mask_count: int
    messages: tuple[dict[str, Any], ...]
    tools: tuple[dict[str, Any], ...]
    steps: tuple[StepLine, ...]
    started_at: float
    ended_at: float
    total_tokens: int
    metadata: Mapping[str, Any]
    has_full_input: bool
    corrected_tool_call: Mapping[str, Any] | None = None

    @property
    def mask_count(self) -> int:
        """질문과 답에서 가린 곳의 수."""
        return sum(self.mask_counts.values())

    @property
    def trace_id(self) -> str:
        """실행 기록 저장소에 적는 번호."""
        return self.sample_id.hex

    @property
    def latency_seconds(self) -> float:
        """턴에 걸린 시간."""
        return self.ended_at - self.started_at


def parse_messages(
    contents: Sequence[tuple[uuid.UUID, Mapping[str, Any]]],
) -> tuple[tuple[uuid.UUID, Message], ...]:
    """
    DB에 저장한 표준 메시지를 되살립니다. 모양이 달라 읽지 못하는 것은 건너뜁니다.

    @param contents: 메시지의 번호와 저장한 값
    @returns: 메시지의 번호와 표준 메시지
    """
    parsed: list[tuple[uuid.UUID, Message]] = []
    for message_id, content in contents:
        try:
            parsed.append((message_id, Message.model_validate(content)))
        except ValidationError:
            continue
    return tuple(parsed)


def _message_text(message: Message) -> str:
    """메시지의 글을 모읍니다. 그림은 자리만 표시합니다."""
    texts = [render_text_part(part) for part in message.parts if isinstance(part, TextPart)]
    texts.extend(IMAGE_PLACEHOLDER for _ in message.images)
    return "\n".join(texts)


def _chat_message(message: Message, masker: Masker) -> dict[str, Any]:
    """표준 메시지 하나를 OpenAI 방식의 대화 메시지로 바꿉니다. 추론 내용은 담지 않습니다."""
    text = masker.text(_message_text(message))
    if message.role is Role.TOOL:
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": text}

    chat: dict[str, Any] = {"role": message.role.value, "content": text}
    if message.role is Role.ASSISTANT and message.tool_calls:
        chat["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(masker.json(call.arguments), ensure_ascii=False),
                },
            }
            for call in message.tool_calls
        ]
    return chat


def _before_answer(material: TurnMaterial) -> list[Message]:
    """그 턴에서 답보다 앞선 메시지(질문, 도구 호출, 도구 결과)를 내줍니다."""
    before: list[Message] = []
    for message_id, message in material.turn_messages:
        if message_id == material.pair.message_id:
            break
        before.append(message)
    return before


def _chat_messages(material: TurnMaterial, output: str, masker: Masker) -> list[dict[str, Any]]:
    """
    대화 전체 형식의 메시지를 만듭니다.

    입력의 전문이 있으면 지시문과 지난 대화, 이 턴의 도구 호출 과정까지 그대로 담고,
    없으면 그 턴의 메시지만 담습니다. 마지막은 표본의 답입니다.
    """
    source: Sequence[Message] = _before_answer(material)
    if material.input_record is not None:
        source = material.input_record.messages
    messages = [_chat_message(message, masker) for message in source]
    messages.append({"role": "assistant", "content": output})
    return messages


def _tool_definitions(material: TurnMaterial) -> list[dict[str, Any]]:
    """모델에 알려 준 도구 정의를 OpenAI 방식으로 바꿉니다. 입력의 전문이 없으면 비어 있습니다."""
    if material.input_record is None:
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in material.input_record.tools
    ]


def _turn_trace(run: TurnRun | None) -> TurnTrace | None:
    """실행 기록의 수치를 되살립니다. 모양이 달라 읽지 못하면 None입니다."""
    if run is None:
        return None
    try:
        return TurnTrace.model_validate(run.trace)
    except ValidationError:
        return None


def _steps(
    material: TurnMaterial,
    *,
    model: str,
    output: str,
    started_at: float,
    ended_at: float,
    masker: Masker,
) -> list[StepLine]:
    """
    턴의 메시지를 따라 실행 기록의 단계를 만듭니다: 모델 호출, 도구 호출, 마지막 답.

    걸린 시간과 토큰 수는 실행 기록에 남은 것을 차례로 맞춰 붙이고, 없으면 0으로 둡니다.
    """
    trace = _turn_trace(material.run)
    model_calls = [call for call in trace.model_calls if not call.discarded] if trace else []
    tool_traces = list(trace.tool_calls) if trace else []
    results = {
        message.tool_call_id: message
        for _, message in material.turn_messages
        if message.role is Role.TOOL
    }

    steps: list[StepLine] = []
    clock = started_at
    for _, message in material.turn_messages:
        if message.role is not Role.ASSISTANT:
            continue

        # 1) 모델 호출 하나
        call = model_calls.pop(0) if model_calls else None
        prompt_tokens = (call.prompt_tokens or 0) if call else 0
        completion_tokens = (call.completion_tokens or 0) if call else 0
        duration = call.total_ms / _MILLISECONDS if call else 0.0
        total = prompt_tokens + completion_tokens
        steps.append(
            StepLine(
                step_type=_STEP_GENERATE,
                timestamp=clock,
                duration_seconds=duration,
                input={"model": model},
                output={
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total,
                    "tokens": total,
                },
            )
        )
        clock += duration

        # 2) 그 호출이 부른 도구들
        for tool_call in message.tool_calls:
            tool_trace = tool_traces.pop(0) if tool_traces else None
            duration = tool_trace.duration_ms / _MILLISECONDS if tool_trace else 0.0
            result = results.get(tool_call.id)
            steps.append(
                StepLine(
                    step_type=_STEP_TOOL_CALL,
                    timestamp=clock,
                    duration_seconds=duration,
                    input={"tool": tool_call.name, "arguments": masker.json(tool_call.arguments)},
                    output={
                        "success": not tool_trace.is_error if tool_trace else result is not None,
                        "result": masker.text(_message_text(result)) if result else "",
                    },
                )
            )
            clock += duration

    # 3) 마지막 답
    steps.append(
        StepLine(
            step_type=_STEP_RESPOND,
            timestamp=ended_at,
            duration_seconds=0.0,
            output={"content": output},
        )
    )
    return steps


def _corrected_tool_call(pair: ConfirmedPair, masker: Masker) -> dict[str, Any] | None:
    """
    고친 답과 함께 남긴 올바른 도구 호출을 묶음에 적을 모양으로 바꿉니다(TR-09). 인자의 글은 가립니다.

    @returns: 도구의 이름과 인자. 도구를 부르지 않았어야 하면 이름이 None, 남기지 않았으면 값 자체가 None
    """
    if pair.corrected_text is None or pair.corrected_tool_name is None:
        return None
    if pair.corrected_tool_name == NO_TOOL_NAME:
        return {"name": None, "arguments": {}}
    arguments = masker.json(dict(pair.corrected_tool_arguments or {}))
    return {"name": pair.corrected_tool_name, "arguments": arguments}


def _without_sensitive_results(material: TurnMaterial) -> TurnMaterial:
    """민감하다고 표시한 도구의 결과를 자리 표시로 바꾼 재료를 내줍니다(TR-13)."""
    ids = [message_id for message_id, _ in material.turn_messages]
    hidden = hide_sensitive_results([message for _, message in material.turn_messages])
    record = material.input_record
    if record is not None:
        record = record.model_copy(update={"messages": hide_sensitive_results(record.messages)})
    return replace(
        material, turn_messages=tuple(zip(ids, hidden, strict=True)), input_record=record
    )


def build_sample(
    material: TurnMaterial, scanner: PrivacyScanner, *, exclude_sensitive: bool = True
) -> BundleSample | None:
    """
    표본 하나를 묶음에 들어갈 값으로 바꿉니다. 글은 모두 가립니다.

    @param material: 표본의 재료
    @param scanner: 개인정보 검사기
    @param exclude_sensitive: 민감하다고 표시한 도구의 결과를 뺄지. 질문과 답은 그대로 담습니다.
    @returns: 묶음에 들어갈 표본. 질문이나 답이 비었거나 점수가 기준에 못 미치면 None
    """
    pair = material.pair
    if pair.score < SCORE_HIGH_FROM:
        return None
    if exclude_sensitive:
        material = _without_sensitive_results(material)

    # 1) 질문과 답을 가립니다. 가린 곳의 수는 이 둘에서만 셉니다(미리 보기와 같은 기준).
    pair_masker = Masker(scanner)
    query = pair_masker.text(pair.question.strip())
    output = pair_masker.text(pair.output.strip())
    if not query or not output:
        return None

    # 2) 시각과 수치
    run = material.run
    trace = _turn_trace(run)
    model = run.profile_id if run else ""
    started = run.started_at if run else pair.answered_at
    started_at = started.timestamp()
    ended_at = started_at + (run.duration_ms / _MILLISECONDS if run else 0.0)
    total_tokens = 0
    if trace is not None:
        total_tokens = sum(
            (call.prompt_tokens or 0) + (call.completion_tokens or 0) for call in trace.model_calls
        )

    # 3) 대화 전체 형식과 실행 기록의 단계. 질문과 답 밖의 글에서 가린 곳은 따로 셉니다.
    extra_masker = Masker(scanner)
    messages = _chat_messages(material, output, extra_masker)
    steps = _steps(
        material,
        model=model,
        output=output,
        started_at=started_at,
        ended_at=ended_at,
        masker=extra_masker,
    )

    # 4) 올바른 도구 호출과 그 밖의 곁들이는 값
    corrected_tool_call = _corrected_tool_call(pair, extra_masker)
    metadata: dict[str, Any] = {
        "source": AGENT_NAME,
        "sample_id": str(pair.sample_id),
        "conversation_id": str(pair.conversation_id),
        "turn_index": pair.turn_index,
        "corrected": pair.corrected_text is not None,
        "has_full_input": material.input_record is not None,
    }
    if corrected_tool_call is not None:
        metadata["corrected_tool_call"] = corrected_tool_call
    if run is not None:
        metadata.update(spec_label=run.spec_label, slot=run.slot, mode=run.mode)

    return BundleSample(
        sample_id=pair.sample_id,
        message_id=pair.message_id,
        query=query,
        output=output,
        feedback=pair.score,
        model=model,
        pair_hash=pair_hash(query, output),
        mask_counts=dict(pair_masker.counts),
        extra_mask_count=sum(extra_masker.counts.values()),
        messages=tuple(messages),
        tools=tuple(_tool_definitions(material)),
        steps=tuple(steps),
        started_at=started_at,
        ended_at=ended_at,
        total_tokens=total_tokens,
        metadata=metadata,
        has_full_input=material.input_record is not None,
        corrected_tool_call=corrected_tool_call,
    )


def sft_line(sample: BundleSample) -> dict[str, Any]:
    """입력과 출력의 쌍 한 줄. OpenJarvis의 `extract_sft_pairs`가 내는 것과 같은 이름입니다."""
    return {
        "input": sample.query,
        "output": sample.output,
        "query_class": classify_query(sample.query),
        "model": sample.model,
        "feedback": sample.feedback,
    }


def conversation_line(sample: BundleSample) -> dict[str, Any]:
    """
    대화 전체 형식 한 줄. 지시문, 지난 대화, 도구 호출 과정, 답과 도구 정의를 담습니다.

    사용자가 올바른 도구 호출을 남긴 표본에는 `corrected_tool_call`을 더합니다(TR-09). 그 표본의
    `messages`에 든 이 턴의 도구 호출은 사용자가 틀렸다고 한 것이므로, 학습기는 그 자리에
    `corrected_tool_call`을 써야 합니다.
    """
    line: dict[str, Any] = {
        "messages": list(sample.messages),
        "tools": list(sample.tools),
        "model": sample.model,
        "feedback": sample.feedback,
        "sample_id": str(sample.sample_id),
    }
    if sample.corrected_tool_call is not None:
        line["corrected_tool_call"] = dict(sample.corrected_tool_call)
    return line


def trace_values(sample: BundleSample) -> tuple[Any, ...]:
    """실행 기록 저장소의 traces 한 줄에 넣을 값을 열의 순서대로 내줍니다."""
    return (
        sample.trace_id,
        sample.query,
        AGENT_NAME,
        sample.model,
        "",
        sample.output,
        _OUTCOME_SUCCESS,
        sample.feedback,
        sample.started_at,
        sample.ended_at,
        sample.total_tokens,
        sample.latency_seconds,
        json.dumps(dict(sample.metadata), ensure_ascii=False),
        json.dumps(list(sample.messages), ensure_ascii=False),
    )


def json_line(value: Mapping[str, Any]) -> bytes:
    """JSON Lines 파일의 한 줄을 만듭니다."""
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def bundle_checksum(files: Sequence[Mapping[str, Any]]) -> str:
    """
    묶음 전체의 체크섬을 만듭니다. 데이터 파일의 이름과 sha256을 이름 순서로 이어 다시 sha256을 냅니다.

    @param files: 파일의 목록(이름, 크기, sha256)
    @returns: 16진수 64자
    """
    lines = sorted(
        f"{item['name']}:{item['sha256']}\n" for item in files if item["name"] in DATASET_DATA_FILES
    )
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


def build_criteria(phrase_count: int, *, exclude_sensitive: bool = True) -> dict[str, Any]:
    """
    묶음의 추출 기준을 만듭니다(TR-01). 목록과 묶음의 설명 파일에 같은 값을 적습니다.

    @param phrase_count: 사용자가 등록한 가릴 문구의 수. 문구 자체는 적지 않습니다.
    @param exclude_sensitive: 민감하다고 표시한 도구의 결과를 뺐는지
    """
    return {
        "sample_status": "confirmed",
        "min_feedback": SCORE_HIGH_FROM,
        "outcome": _OUTCOME_SUCCESS,
        "dedupe": "query_and_output",
        "masked_kinds": [kind.value for kind in MaskKind],
        "masked_phrase_count": phrase_count,
        "sensitive_tool_results": "excluded" if exclude_sensitive else "included",
    }


def build_manifest(
    *,
    version: int,
    created_at: datetime,
    criteria: Mapping[str, Any],
    sample_count: int,
    skipped: Mapping[str, int],
    mask_counts: Mapping[str, int],
    extra_mask_count: int,
    full_input_count: int,
    files: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """
    묶음의 설명 파일(manifest.json)의 내용을 만듭니다.

    @param skipped: 넣지 않은 표본의 수(까닭별)
    @param extra_mask_count: 질문과 답 밖의 글에서 가린 곳의 수
    @param full_input_count: 지시문과 지난 대화까지 담은 표본의 수
    @param files: 데이터 파일의 목록(이름, 크기, sha256)
    """
    return {
        "format": EXPORT_FORMAT,
        "version": version,
        "created_at": created_at.isoformat(),
        "criteria": dict(criteria),
        "sample_count": sample_count,
        "skipped": dict(skipped),
        "mask_count": sum(mask_counts.values()),
        "mask_counts": dict(mask_counts),
        "conversation_extra_mask_count": extra_mask_count,
        "full_input_count": full_input_count,
        "files": [dict(item) for item in files],
        "checksum": bundle_checksum(files),
    }
