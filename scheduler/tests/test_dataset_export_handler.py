"""
@file test_dataset_export_handler.py
@description 학습 데이터 묶음 만들기 처리기가 확정한 표본을 가려 파일 넷을 만들고 목록에 적는지, 실패하면 뒷정리를 하는지 실제 PostgreSQL로 확인합니다.
@module scheduler.tests.test_dataset_export_handler

작업 실행기를 거쳐 돌리므로 실패한 뒤의 뒷정리(목록의 실패 표시, 쓰다 만 파일 지우기)까지 함께 봅니다.
"""

import hashlib
import json
import sqlite3
import uuid
from collections.abc import AsyncIterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine

from harness.engines.ports import ToolDefinition
from harness.engines.profile import GenerationDefaults
from harness.loop.input_codec import encode_record
from harness.loop.modes import ExecutionMode
from harness.loop.trace import ModelCallTrace, TurnInputRecord, TurnOutcome, TurnTrace
from harness.messages import (
    SENSITIVE_RESULT_PLACEHOLDER,
    Message,
    MessageMeta,
    ToolCall,
    assistant_message,
    system_message,
    tool_message,
    user_message,
)
from scheduler.jobs.dataset_export.handler import DatasetExportHandler
from scheduler.jobs.runner import JobRunner
from shared.config.settings import JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.conversations import ConversationRow, MessageRow, TurnTraceRow
from shared.db.tables.feedback import (
    DatasetExportItemRow,
    DatasetExportRow,
    FeedbackEventRow,
    TrainingSampleRow,
)
from shared.db.tables.jobs import JobRow
from shared.db.tables.settings import SettingRow
from shared.domain.datasets import (
    CONVERSATIONS_FILE,
    EXPORT_ID_PAYLOAD_KEY,
    MANIFEST_FILE,
    SFT_PAIRS_FILE,
    TRACE_STORE_FILE,
    DatasetExportStatus,
)
from shared.domain.feedback import (
    EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY,
    MASKED_PHRASES_SETTING_KEY,
    pair_hash,
)
from shared.domain.jobs import JobEventKind, JobKind, JobStatus
from shared.ports.data_storage import StoredObject
from shared.storage.keys import StorageKey, dataset_export_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
_STARTED = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
_ALL_FILES = (TRACE_STORE_FILE, SFT_PAIRS_FILE, CONVERSATIONS_FILE, MANIFEST_FILE)
# 턴 하나가 차지하는 메시지 자리의 수. 도구 호출이 낀 턴도 다음 턴과 자리가 겹치지 않게 합니다.
_TURN_SPAN = 10


class _FailingStorage(LocalFileStorage):
    """정해 둔 이름의 파일을 쓸 때 오류를 내는 저장소."""

    fail_on: str | None = None

    async def write_stream(self, key: StorageKey, chunks: AsyncIterator[bytes]) -> StoredObject:
        if self.fail_on is not None and key.name.endswith(self.fail_on):
            raise OSError("disk full")
        return await super().write_stream(key, chunks)


class _Rig:
    """처리기와 준비물을 한데 묶은 시험대."""

    def __init__(self, session_factory: SessionFactory, storage_root: Path) -> None:
        self.session_factory = session_factory
        self.storage = _FailingStorage(storage_root)
        handler = DatasetExportHandler(
            session_factory=session_factory, storage=self.storage, now=lambda: _NOW
        )
        self.runner = JobRunner(
            session_factory=session_factory,
            handlers=[handler],
            settings=JobQueueSettings(poll_seconds=0.01, heartbeat_seconds=30, _env_file=None),
        )

    async def add_conversation(self, *, recorded: bool = True) -> uuid.UUID:
        async with session_scope(self.session_factory) as session:
            row = ConversationRow(recorded=recorded)
            session.add(row)
            await session.flush()
            return row.id

    async def add_sample(
        self,
        conversation_id: uuid.UUID,
        turn_index: int,
        question: str,
        answer: str,
        *,
        corrected: str | None = None,
        with_input: bool = False,
        sensitive_result: str | None = None,
        correct_tool: tuple[str, dict[str, object]] | None = None,
    ) -> uuid.UUID:
        """
        턴 하나(질문과 답)와 그 답의 확정 표본을 넣습니다.

        sensitive_result를 주면 질문과 답 사이에 민감한 도구(클립보드 읽기)의 호출과 결과가 들어갑니다.
        correct_tool을 주면 고친 답과 함께 올바른 도구 호출(이름과 넘길 값)을 남깁니다.
        """
        before: list[Message] = [user_message(question)]
        if sensitive_result is not None:
            call = ToolCall(id="c1", name="read_clipboard", arguments={})
            before.append(assistant_message("", tool_calls=(call,)))
            before.append(tool_message("c1", sensitive_result, meta=MessageMeta(sensitive=True)))
        turn: list[Message] = [*before, assistant_message(answer)]
        async with session_scope(self.session_factory) as session:
            rows = [
                MessageRow(
                    conversation_id=conversation_id,
                    position=turn_index * _TURN_SPAN + offset,
                    turn_index=turn_index,
                    role=message.role.value,
                    source=message.source.value,
                    trust=message.trust.value,
                    plain_text=message.plain_text,
                    content=message.model_dump(mode="json"),
                )
                for offset, message in enumerate(turn)
            ]
            session.add_all(rows)
            await session.flush()
            answer_id = rows[-1].id

            session.add(
                FeedbackEventRow(
                    conversation_id=conversation_id,
                    turn_index=turn_index,
                    message_id=answer_id,
                    kind="correction" if corrected else "rating",
                    score=0.0 if corrected else 1.0,
                    origin="user_rating",
                    corrected_text=corrected,
                    corrected_tool_name=correct_tool[0] if correct_tool else None,
                    corrected_tool_arguments=correct_tool[1] if correct_tool else None,
                    reason_tags=[],
                    channel="screen",
                )
            )
            sample = TrainingSampleRow(
                conversation_id=conversation_id,
                turn_index=turn_index,
                message_id=answer_id,
                status="confirmed",
                decided_by="auto",
                score=1.0,
                has_correction=corrected is not None,
                pair_hash=pair_hash(question, corrected or answer),
            )
            session.add(sample)

            turn_id = uuid.uuid4().hex
            input_key: str | None = None
            if with_input:
                input_key = f"traces/inputs/{turn_id}.json.gz"
            trace = TurnTrace(
                turn_id=turn_id,
                conversation_id=str(conversation_id),
                slot="chat",
                spec_label="screen_chat@1",
                profile_id="gemma-4",
                mode=ExecutionMode.SCREEN_CHAT,
                started_at=_STARTED,
                duration_ms=1500,
                model_calls=(
                    ModelCallTrace(index=0, prompt_tokens=50, completion_tokens=10, total_ms=1500),
                ),
                outcome=TurnOutcome.COMPLETED,
            )
            session.add(
                TurnTraceRow(
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    slot="chat",
                    spec_label="screen_chat@1",
                    profile_id="gemma-4",
                    mode="screen_chat",
                    outcome="completed",
                    duration_ms=1500,
                    trace=trace.model_dump(mode="json"),
                    started_at=_STARTED,
                    turn_index=turn_index,
                    input_key=input_key,
                )
            )
            await session.flush()
            sample_id = sample.id

        if with_input:
            record = TurnInputRecord(
                turn_id=turn_id,
                conversation_id=str(conversation_id),
                turn_index=turn_index,
                messages=(system_message("너는 프라이데이다."), *before),
                tools=(ToolDefinition(name="get_time", description="지금 시각"),),
                generation=GenerationDefaults(),
            )
            assert input_key is not None
            await self.storage.write_bytes(StorageKey.parse(input_key), encode_record(record))
        return sample_id

    async def request_export(self) -> uuid.UUID:
        """백엔드가 하듯 묶음을 등록하고 만들기 작업을 큐에 넣습니다."""
        async with session_scope(self.session_factory) as session:
            exports = DatasetExportRepository(session)
            export = await exports.create()
            job = await JobsRepository(session).create(
                JobKind.DATASET_EXPORT, {EXPORT_ID_PAYLOAD_KEY: str(export.id)}
            )
            await exports.set_job(export.id, job.id)
            return export.id

    async def export(self, export_id: uuid.UUID) -> DatasetExportRow:
        async with session_scope(self.session_factory) as session:
            row = await DatasetExportRepository(session).get(export_id)
            assert row is not None
            return row

    async def job(self) -> JobRow:
        async with session_scope(self.session_factory) as session:
            jobs = await JobsRepository(session).list_recent(kind=JobKind.DATASET_EXPORT, limit=1)
            return jobs[0]

    async def steps(self) -> list[str]:
        job = await self.job()
        async with session_scope(self.session_factory) as session:
            events = await JobsRepository(session).list_events(job.id)
            return [event.message for event in events if event.kind == JobEventKind.STEP.value]

    async def read(self, version: int, name: str) -> bytes:
        return await self.storage.read_bytes(dataset_export_key(version, name))

    async def lines(self, version: int, name: str) -> list[dict[str, Any]]:
        text = (await self.read(version, name)).decode("utf-8")
        return [json.loads(line) for line in text.splitlines()]

    async def has_any_file(self, version: int) -> bool:
        for name in _ALL_FILES:
            if await self.storage.stat(dataset_export_key(version, name)) is not None:
                return True
        return False


async def _clear(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
        await session.execute(delete(DatasetExportRow))
        await session.execute(delete(TrainingSampleRow))
        await session.execute(delete(SettingRow).where(SettingRow.key.like("feedback.%")))


@pytest.fixture
async def rig(db_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[_Rig]:
    session_factory = create_session_factory(db_engine)
    await _clear(session_factory)
    yield _Rig(session_factory, tmp_path)
    await _clear(session_factory)


async def test_export_writes_four_files_and_records_the_bundle(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    first = await rig.add_sample(
        conversation_id, 0, "내 번호는 010-1234-5678이야", "기억해 두겠습니다.", with_input=True
    )
    second = await rig.add_sample(
        conversation_id, 1, "수도가 어디야", "부산입니다.", corrected="서울입니다."
    )
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    # 목록: 준비됨, 표본 수와 가린 곳의 수, 파일과 체크섬
    export = await rig.export(export_id)
    assert export.status == DatasetExportStatus.READY.value
    assert export.sample_count == 2
    assert export.mask_count == 1
    assert export.mask_counts["phone"] == 1
    assert export.finished_at == _NOW
    assert export.criteria["min_feedback"] == 0.7
    assert [item["name"] for item in export.files] == list(_ALL_FILES)
    assert export.checksum is not None and len(export.checksum) == 64
    for item in export.files:
        data = await rig.read(export.version, item["name"])
        assert item["size_bytes"] == len(data)
        assert item["sha256"] == hashlib.sha256(data).hexdigest()

    # 입력과 출력의 쌍: 번호는 가려지고, 고친 답이 답이 됩니다.
    pairs = await rig.lines(export.version, SFT_PAIRS_FILE)
    assert pairs == [
        {
            "input": "내 번호는 [전화번호 가림]이야",
            "output": "기억해 두겠습니다.",
            "query_class": "short",
            "model": "gemma-4",
            "feedback": 1.0,
        },
        {
            "input": "수도가 어디야",
            "output": "서울입니다.",
            "query_class": "short",
            "model": "gemma-4",
            "feedback": 1.0,
        },
    ]

    # 대화 전체 형식: 입력의 전문이 있으면 지시문과 도구 정의까지, 없으면 그 턴만
    conversations = await rig.lines(export.version, CONVERSATIONS_FILE)
    assert [message["role"] for message in conversations[0]["messages"]] == [
        "system",
        "user",
        "assistant",
    ]
    assert conversations[0]["messages"][1]["content"] == "내 번호는 [전화번호 가림]이야"
    assert conversations[0]["tools"][0]["function"]["name"] == "get_time"
    assert conversations[0]["sample_id"] == str(first)
    assert [message["role"] for message in conversations[1]["messages"]] == ["user", "assistant"]
    assert conversations[1]["messages"][-1]["content"] == "서울입니다."
    assert conversations[1]["tools"] == []

    # 기록 저장소 파일
    path = rig.storage.local_path(dataset_export_key(export.version, TRACE_STORE_FILE))
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute(
            "SELECT trace_id, query, result, outcome, feedback, total_tokens FROM traces ORDER BY id"
        ).fetchall()
        assert rows == [
            (first.hex, "내 번호는 [전화번호 가림]이야", "기억해 두겠습니다.", "success", 1.0, 60),
            (second.hex, "수도가 어디야", "서울입니다.", "success", 1.0, 60),
        ]
        step_types = connection.execute(
            "SELECT step_type FROM trace_steps WHERE trace_id = ? ORDER BY step_index", (first.hex,)
        ).fetchall()
        assert step_types == [("generate",), ("respond",)]

    # 설명 파일
    manifest = json.loads(await rig.read(export.version, MANIFEST_FILE))
    assert manifest["version"] == export.version
    assert manifest["sample_count"] == 2
    assert manifest["full_input_count"] == 1
    assert manifest["checksum"] == export.checksum
    assert manifest["created_at"] == _NOW.isoformat()

    # 묶음에 든 표본과 작업
    async with session_scope(rig.session_factory) as session:
        items = (
            (
                await session.execute(
                    select(DatasetExportItemRow).where(DatasetExportItemRow.export_id == export_id)
                )
            )
            .scalars()
            .all()
        )
    assert {item.sample_id for item in items} == {first, second}
    job = await rig.job()
    assert job.status == JobStatus.SUCCEEDED.value
    assert job.result == {"export_id": str(export_id), "version": export.version, "sample_count": 2}
    assert await rig.steps() == ["collect", "write", "record"]


async def test_the_correct_tool_call_left_with_a_correction_reaches_the_bundle(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_sample(
        conversation_id,
        0,
        "민수에게 메일 보내 줘",
        "보낼 수 없습니다.",
        corrected="메일을 보냈습니다.",
        correct_tool=("send_mail", {"to": "minsu@example.co.kr"}),
    )
    await rig.add_sample(conversation_id, 1, "수도가 어디야", "서울입니다.")
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    export = await rig.export(export_id)
    conversations = await rig.lines(export.version, CONVERSATIONS_FILE)
    # 넘길 값에 든 개인정보는 가리고, 올바른 도구 호출을 남기지 않은 표본에는 이름이 없습니다.
    assert conversations[0]["corrected_tool_call"] == {
        "name": "send_mail",
        "arguments": {"to": "[이메일 가림]"},
    }
    assert "corrected_tool_call" not in conversations[1]


async def test_original_text_never_reaches_the_files(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_sample(
        conversation_id,
        0,
        "달빛 프로젝트 담당자 메일은 kim@example.com이야",
        "네, 달빛 프로젝트로 적어 두겠습니다.",
        with_input=True,
    )
    async with session_scope(rig.session_factory) as session:
        await SettingsRepository(session).set(MASKED_PHRASES_SETTING_KEY, ["달빛 프로젝트"])
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    export = await rig.export(export_id)
    assert export.status == DatasetExportStatus.READY.value
    assert export.mask_counts["phrase"] == 2
    assert export.mask_counts["email"] == 1
    assert export.criteria["masked_phrase_count"] == 1
    for name in _ALL_FILES:
        data = await rig.read(export.version, name)
        assert "달빛 프로젝트".encode() not in data
        assert b"kim@example.com" not in data


async def test_sensitive_tool_results_are_left_out_unless_the_switch_is_off(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_sample(
        conversation_id,
        0,
        "복사한 거 요약해 줘",
        "월세 날에 관한 메모입니다.",
        with_input=True,
        sensitive_result="통장 메모: 월세 날",
    )

    # 1) 정한 적이 없으면 뺍니다.
    excluded_id = await rig.request_export()
    assert await rig.runner.run_once() is True
    excluded = await rig.export(excluded_id)
    assert excluded.status == DatasetExportStatus.READY.value
    assert excluded.criteria["sensitive_tool_results"] == "excluded"
    for name in _ALL_FILES:
        assert "통장 메모".encode() not in await rig.read(excluded.version, name)
    [line] = await rig.lines(excluded.version, CONVERSATIONS_FILE)
    assert line["messages"][3]["content"] == SENSITIVE_RESULT_PLACEHOLDER

    # 2) 사용자가 스위치를 끄면 그대로 담습니다.
    async with session_scope(rig.session_factory) as session:
        await SettingsRepository(session).set(EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY, False)
    included_id = await rig.request_export()
    assert await rig.runner.run_once() is True
    included = await rig.export(included_id)
    assert included.criteria["sensitive_tool_results"] == "included"
    [line] = await rig.lines(included.version, CONVERSATIONS_FILE)
    assert line["messages"][3]["content"] == "통장 메모: 월세 날"


async def test_same_pair_goes_in_once(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_sample(conversation_id, 0, "안녕", "안녕하세요.")
    await rig.add_sample(conversation_id, 1, "안녕", "안녕하세요.")
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    export = await rig.export(export_id)
    assert export.sample_count == 1
    assert len(await rig.lines(export.version, SFT_PAIRS_FILE)) == 1
    manifest = json.loads(await rig.read(export.version, MANIFEST_FILE))
    assert manifest["skipped"] == {"duplicate": 1}


async def test_unrecorded_conversations_are_left_out(rig: _Rig) -> None:
    recorded = await rig.add_conversation()
    hidden = await rig.add_conversation(recorded=False)
    await rig.add_sample(recorded, 0, "하나", "답 하나")
    await rig.add_sample(hidden, 0, "둘", "답 둘")
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    export = await rig.export(export_id)
    pairs = await rig.lines(export.version, SFT_PAIRS_FILE)
    assert [pair["input"] for pair in pairs] == ["하나"]


async def test_no_confirmed_samples_fails_and_leaves_no_files(rig: _Rig) -> None:
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    export = await rig.export(export_id)
    assert export.status == DatasetExportStatus.FAILED.value
    assert export.error_code == "export_no_samples"
    assert export.finished_at == _NOW
    assert await rig.has_any_file(export.version) is False
    job = await rig.job()
    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "export_no_samples"


async def test_storage_failure_marks_the_bundle_failed_and_removes_partial_files(
    rig: _Rig,
) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_sample(conversation_id, 0, "안녕", "안녕하세요.")
    rig.storage.fail_on = MANIFEST_FILE
    export_id = await rig.request_export()

    assert await rig.runner.run_once() is True

    export = await rig.export(export_id)
    assert export.status == DatasetExportStatus.FAILED.value
    assert export.sample_count == 0
    assert await rig.has_any_file(export.version) is False
    assert (await rig.job()).status == JobStatus.FAILED.value


async def test_missing_bundle_row_fails_the_job(rig: _Rig) -> None:
    async with session_scope(rig.session_factory) as session:
        await JobsRepository(session).create(
            JobKind.DATASET_EXPORT, {EXPORT_ID_PAYLOAD_KEY: str(uuid.uuid4())}
        )

    assert await rig.runner.run_once() is True

    job = await rig.job()
    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "export_not_found"


async def test_versions_are_never_reused(rig: _Rig) -> None:
    async with session_scope(rig.session_factory) as session:
        exports = DatasetExportRepository(session)
        first = await exports.create()
        assert await exports.next_version() == first.version + 1
        assert await exports.delete(first.id) is True
        # 지운 뒤에도 다음 번호는 그대로입니다.
        assert await exports.next_version() == first.version + 1
        second = await exports.create()
        assert second.version == first.version + 1
