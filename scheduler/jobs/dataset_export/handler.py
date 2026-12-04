"""
@file handler.py
@description 학습 데이터 묶음 만들기(SCH-JOBS) — 확정한 표본을 OpenJarvis 형식의 파일로 만들어 Data Storage에 둡니다(TR-01, TR-06, TR-12).
@module scheduler.jobs.dataset_export.handler

모으기 → 쓰기 → 기록의 세 단계입니다. 표본을 쪽 단위로 읽어 개인정보를 가리고, 같은 쌍은 한 번만 넣어
임시 폴더에 파일 셋을 만듭니다: OpenJarvis의 기록 저장소(traces.db), 입력과 출력의 쌍(sft_pairs.jsonl),
대화 전체 형식(conversations.jsonl). 다 만들면 설명 파일(manifest.json)과 함께 Data Storage의
"exports/v<버전>/"으로 옮기고, 목록에 표본 수와 체크섬을 적습니다.
묶음은 이 PC 밖으로 보내지 않습니다(NF-06). 옮기는 일은 사용자가 직접 합니다.
"""

import asyncio
import hashlib
import json
import logging
import tempfile
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

from harness.loop.input_codec import decode_record
from harness.loop.trace import TurnInputRecord
from scheduler.jobs.dataset_export.bundle import (
    BundleSample,
    TurnMaterial,
    build_criteria,
    build_manifest,
    build_sample,
    bundle_checksum,
    conversation_line,
    json_line,
    parse_messages,
    sft_line,
)
from scheduler.jobs.dataset_export.trace_store import TraceStoreError, TraceStoreWriter
from scheduler.jobs.ports import JobContext, JobError
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository, ExportItem
from shared.db.repositories.export_read_repository import (
    ConfirmedPair,
    ExportReadRepository,
    TurnRun,
)
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.datasets import (
    CONVERSATIONS_FILE,
    DATASET_DATA_FILES,
    EXPORT_ID_PAYLOAD_KEY,
    MANIFEST_FILE,
    SFT_PAIRS_FILE,
    TRACE_STORE_FILE,
    DatasetExportStatus,
    DatasetExportStep,
)
from shared.domain.feedback import (
    EXCLUDE_SENSITIVE_TOOLS_DEFAULT,
    EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY,
    MASKED_PHRASES_SETTING_KEY,
)
from shared.domain.jobs import JobKind, JobStatus
from shared.ports.data_storage import DataStorage, StorageObjectNotFoundError
from shared.privacy.scan import PrivacyScanner, normalize_phrases
from shared.storage.keys import InvalidStorageKeyError, StorageKey, dataset_export_key

logger = logging.getLogger(__name__)

_PAGE_SIZE = 200
_CHUNK_BYTES = 1024 * 1024
_CANCELLED_CODE = "export_cancelled"
_FAILED_CODE = "export_failed"
_SKIP_DUPLICATE = "duplicate"
_SKIP_UNUSABLE = "unusable"

# 단계가 시작될 때의 전체 진행 정도. 모으기가 시간의 대부분을 씁니다.
_STEP_PROGRESS: dict[DatasetExportStep, float] = {
    DatasetExportStep.COLLECT: 0.0,
    DatasetExportStep.WRITE: 0.85,
    DatasetExportStep.RECORD: 0.97,
}


@dataclass
class _ExportState:
    """단계 사이에 넘기는 값."""

    export_id: uuid.UUID
    version: int
    folder: Path
    scanner: PrivacyScanner
    criteria: dict[str, Any]
    exclude_sensitive: bool = True
    seen_hashes: set[str] = field(default_factory=set)
    items: list[ExportItem] = field(default_factory=list)
    mask_counts: Counter[str] = field(default_factory=Counter)
    skipped: Counter[str] = field(default_factory=Counter)
    extra_mask_count: int = 0
    full_input_count: int = 0


@dataclass
class _Outputs:
    """임시 폴더에 여는 파일 셋."""

    traces: TraceStoreWriter
    pairs: BinaryIO
    conversations: BinaryIO


class DatasetExportHandler:
    """
    학습 데이터 묶음 만들기 작업의 처리기.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터
    @param now: 지금 시각(UTC)을 주는 함수
    """

    kind = JobKind.DATASET_EXPORT

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: DataStorage,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._now = now

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        """
        묶음 하나를 만듭니다.

        @param job: 작업의 손잡이
        @returns 작업에 남길 결과(묶음 번호, 버전, 표본 수)
        @raises JobError 넣을 표본이 없거나 파일을 만들지 못했을 때
        """
        export_id, version = await self._load(job)
        phrases = await self._read_phrases()
        exclude_sensitive = await self._read_exclude_sensitive()

        with tempfile.TemporaryDirectory(prefix="friday-export-") as folder:
            state = _ExportState(
                export_id=export_id,
                version=version,
                folder=Path(folder),
                scanner=PrivacyScanner(phrases),
                criteria=build_criteria(len(phrases), exclude_sensitive=exclude_sensitive),
                exclude_sensitive=exclude_sensitive,
            )

            await self._enter(job, DatasetExportStep.COLLECT)
            await self._collect(job, state)
            if not state.items:
                raise JobError("export_no_samples", "묶음에 넣을 확정 표본이 없습니다")

            await self._enter(job, DatasetExportStep.WRITE)
            files, checksum = await self._store(job, state)

            await self._enter(job, DatasetExportStep.RECORD)
            await self._record(state, files, checksum)

        logger.info("학습 데이터 묶음을 만들었습니다: v%d (%d건)", version, len(state.items))
        return {"export_id": str(export_id), "version": version, "sample_count": len(state.items)}

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """
        끝까지 만들지 못한 묶음을 목록에 실패로 남기고, 쓰다 만 파일을 지웁니다.

        @param job: 작업의 손잡이
        @param status: 끝난 상태(실패, 취소)
        @param error_code: 실패한 이유의 부호
        """
        export_id = _export_id_of(job)
        if export_id is None:
            return

        code = error_code or _FAILED_CODE
        if status is JobStatus.CANCELLED:
            code = _CANCELLED_CODE

        async with session_scope(self._session_factory) as session:
            exports = DatasetExportRepository(session)
            row = await exports.get(export_id)
            if row is None:
                return
            version = row.version
            # 이미 다 만든 묶음은 건드리지 않습니다.
            if not await exports.mark_failed(export_id, code, finished_at=self._now()):
                return

        for name in (*DATASET_DATA_FILES, MANIFEST_FILE):
            await self._storage.delete(dataset_export_key(version, name))

    # ── 단계 ─────────────────────────────────────────────

    @staticmethod
    async def _enter(job: JobContext, step: DatasetExportStep) -> None:
        """단계에 들어섰음을 적습니다. 취소 요청이 있으면 여기서 멈춥니다."""
        await job.enter_step(step.value, progress=_STEP_PROGRESS[step])

    async def _load(self, job: JobContext) -> tuple[uuid.UUID, int]:
        """작업의 값에서 만들 묶음을 찾습니다."""
        export_id = _export_id_of(job)
        if export_id is None:
            raise JobError("export_payload_invalid", "작업에 묶음 번호가 없습니다")

        async with session_scope(self._session_factory) as session:
            row = await DatasetExportRepository(session).get(export_id)
            if row is None:
                raise JobError("export_not_found", "만들 묶음이 목록에 없습니다")
            if row.status == DatasetExportStatus.READY.value:
                raise JobError("export_already_built", "이미 다 만든 묶음입니다")
            return export_id, row.version

    async def _read_phrases(self) -> list[str]:
        """사용자가 등록한 가릴 문구를 읽습니다."""
        async with session_scope(self._session_factory) as session:
            value = await SettingsRepository(session).get(MASKED_PHRASES_SETTING_KEY)
        return normalize_phrases(value)

    async def _read_exclude_sensitive(self) -> bool:
        """민감하다고 표시한 도구의 결과를 뺄지 읽습니다. 정한 적이 없으면 뺍니다(TR-13)."""
        async with session_scope(self._session_factory) as session:
            value = await SettingsRepository(session).get(EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY)
        return value if isinstance(value, bool) else EXCLUDE_SENSITIVE_TOOLS_DEFAULT

    async def _collect(self, job: JobContext, state: _ExportState) -> None:
        """1) 모으기: 확정한 표본을 쪽 단위로 읽어 가리고, 임시 폴더의 파일 셋에 적습니다."""
        async with session_scope(self._session_factory) as session:
            total = await ExportReadRepository(session).count_confirmed()

        try:
            traces = await asyncio.to_thread(TraceStoreWriter, state.folder / TRACE_STORE_FILE)
            await self._collect_into(job, state, traces, total)
        except TraceStoreError as error:
            raise JobError("export_trace_store_failed", str(error)) from error

    async def _collect_into(
        self, job: JobContext, state: _ExportState, traces: TraceStoreWriter, total: int
    ) -> None:
        """표본을 끝까지 읽어 파일 셋에 적고, 기록 저장소 파일을 확정해 닫습니다."""
        span = _STEP_PROGRESS[DatasetExportStep.WRITE]
        is_complete = False
        try:
            with (
                (state.folder / SFT_PAIRS_FILE).open("wb") as pairs,
                (state.folder / CONVERSATIONS_FILE).open("wb") as conversations,
            ):
                outputs = _Outputs(traces=traces, pairs=pairs, conversations=conversations)
                offset = 0
                while True:
                    materials = await self._read_page(offset)
                    if not materials:
                        break
                    offset += len(materials)

                    # 가리기와 파일 쓰기는 막히는 일이라 다른 스레드에 맡깁니다.
                    await asyncio.to_thread(_write_page, state, outputs, materials)
                    fraction = min(offset / total, 1.0) if total else 1.0
                    await job.report_progress(fraction * span)
            is_complete = True
        finally:
            # 끝까지 갔을 때만 확정합니다. 중간에 그만두면 확정하지 않고 닫습니다.
            await asyncio.to_thread(_close_quietly, traces, is_complete)

    async def _read_page(self, offset: int) -> list[TurnMaterial]:
        """확정한 표본 한 쪽을 실행 기록, 그 턴의 메시지, 입력의 전문과 함께 읽습니다."""
        async with session_scope(self._session_factory) as session:
            reads = ExportReadRepository(session)
            pairs = await reads.confirmed_pairs(limit=_PAGE_SIZE, offset=offset)
            details = await reads.turn_details(
                [(pair.conversation_id, pair.turn_index) for pair in pairs]
            )

        materials: list[TurnMaterial] = []
        for pair in pairs:
            detail = details.get((pair.conversation_id, pair.turn_index))
            run = detail.run if detail else None
            materials.append(
                TurnMaterial(
                    pair=pair,
                    run=run,
                    turn_messages=parse_messages(detail.messages) if detail else (),
                    input_record=await self._read_input(pair, run),
                )
            )
        return materials

    async def _read_input(self, pair: ConfirmedPair, run: TurnRun | None) -> TurnInputRecord | None:
        """턴에 넣은 입력의 전문을 읽습니다. 남아 있지 않거나 읽지 못하면 None입니다."""
        if run is None or run.input_key is None:
            return None
        try:
            data = await self._storage.read_bytes(StorageKey.parse(run.input_key))
            return decode_record(data)
        except (StorageObjectNotFoundError, InvalidStorageKeyError, ValueError, OSError):
            logger.warning(
                "표본의 입력 전문을 읽지 못해 그 턴의 메시지만 담습니다: %s", pair.sample_id
            )
            return None

    async def _store(
        self, job: JobContext, state: _ExportState
    ) -> tuple[list[dict[str, Any]], str]:
        """2) 쓰기: 임시 폴더의 파일과 설명 파일을 Data Storage로 옮깁니다."""
        files: list[dict[str, Any]] = []
        for name in DATASET_DATA_FILES:
            job.raise_if_cancelled()
            files.append(await self._upload(state.version, name, state.folder / name))

        # 설명 파일은 데이터 파일의 체크섬이 나온 뒤에 만듭니다.
        checksum = bundle_checksum(files)
        manifest = build_manifest(
            version=state.version,
            created_at=self._now(),
            criteria=state.criteria,
            sample_count=len(state.items),
            skipped=dict(state.skipped),
            mask_counts=dict(state.mask_counts),
            extra_mask_count=state.extra_mask_count,
            full_input_count=state.full_input_count,
            files=files,
        )
        manifest_path = state.folder / MANIFEST_FILE
        text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        await asyncio.to_thread(manifest_path.write_text, text, "utf-8")
        files.append(await self._upload(state.version, MANIFEST_FILE, manifest_path))
        return files, checksum

    async def _upload(self, version: int, name: str, path: Path) -> dict[str, Any]:
        """파일 하나를 Data Storage에 올리며 크기와 sha256을 냅니다."""
        digest = hashlib.sha256()

        async def chunks() -> AsyncIterator[bytes]:
            with path.open("rb") as source:
                while chunk := await asyncio.to_thread(source.read, _CHUNK_BYTES):
                    digest.update(chunk)
                    yield chunk

        stored = await self._storage.write_stream(dataset_export_key(version, name), chunks())
        return {"name": name, "size_bytes": stored.size_bytes, "sha256": digest.hexdigest()}

    async def _record(
        self, state: _ExportState, files: Sequence[dict[str, Any]], checksum: str
    ) -> None:
        """3) 기록: 목록에 표본 수, 가린 곳의 수, 파일과 체크섬을 적고 준비됨으로 바꿉니다."""
        async with session_scope(self._session_factory) as session:
            exports = DatasetExportRepository(session)
            await exports.replace_items(state.export_id, state.items)
            await exports.mark_ready(
                state.export_id,
                criteria=state.criteria,
                sample_count=len(state.items),
                mask_count=sum(state.mask_counts.values()),
                mask_counts=dict(state.mask_counts),
                files=list(files),
                checksum=checksum,
                finished_at=self._now(),
            )


def _write_page(state: _ExportState, outputs: _Outputs, materials: Sequence[TurnMaterial]) -> None:
    """표본 한 쪽을 가려 파일 셋에 적습니다. 같은 쌍은 처음 것만 넣습니다."""
    for material in materials:
        sample = build_sample(material, state.scanner, exclude_sensitive=state.exclude_sensitive)
        if sample is None:
            state.skipped[_SKIP_UNUSABLE] += 1
            continue
        if sample.pair_hash in state.seen_hashes:
            state.skipped[_SKIP_DUPLICATE] += 1
            continue

        state.seen_hashes.add(sample.pair_hash)
        outputs.traces.add(sample)
        outputs.pairs.write(json_line(sft_line(sample)))
        outputs.conversations.write(json_line(conversation_line(sample)))
        _count(state, sample)


def _count(state: _ExportState, sample: BundleSample) -> None:
    """묶음에 넣은 표본 하나를 수에 더합니다."""
    state.items.append(
        ExportItem(
            sample_id=sample.sample_id,
            message_id=sample.message_id,
            pair_hash=sample.pair_hash,
            mask_count=sample.mask_count,
        )
    )
    for kind, count in sample.mask_counts.items():
        state.mask_counts[kind.value] += count
    state.extra_mask_count += sample.extra_mask_count
    if sample.has_full_input:
        state.full_input_count += 1


def _close_quietly(traces: TraceStoreWriter, commit: bool) -> None:
    """기록 저장소 파일을 닫습니다. 중간에 그만둘 때의 닫기 오류는 본래의 오류를 가리지 않게 넘깁니다."""
    try:
        traces.close(commit=commit)
    except TraceStoreError:
        if commit:
            raise
        logger.warning("쓰다 만 기록 저장소 파일을 닫지 못했습니다")


def _export_id_of(job: JobContext) -> uuid.UUID | None:
    """작업의 값에서 묶음 번호를 꺼냅니다. 없거나 모양이 다르면 None입니다."""
    value = job.payload.get(EXPORT_ID_PAYLOAD_KEY)
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None
