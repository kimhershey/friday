"""
@file handler.py
@description 모델 가져오기(SCH-JOBS) — 가져오기 작업의 일곱 단계를 차례로 수행합니다(EX-04).
@module scheduler.jobs.model_import.handler

받기 → 확인 → 라이선스 기록 → 프로필 연결 → 시험 적재 → 측정 → 등록. 단계마다 작업에 진행을 적어
화면이 "검증 중 5 / 7"처럼 보여 줄 수 있게 하고, 단계 사이에 취소 요청을 확인합니다.
어느 단계에서든 실패하면 등록부에 실패와 그 이유의 부호를 남깁니다.
"""

import logging
import re
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

from harness.engines.profile import ModelProfile
from harness.engines.profile_loader import (
    DEFAULT_PROFILE_ID,
    list_profile_ids,
    load_profile,
    load_profile_or_default,
)
from scheduler.gpu.manager import EngineNotConfiguredError, TrialLoadError, TrialServer
from scheduler.gpu.plan import ModelSource
from scheduler.jobs.model_import.download import DownloadError, ModelDownloader
from scheduler.jobs.model_import.file_check import FileFacts, FileFormatError, inspect_file
from scheduler.jobs.model_import.profile_match import choose_profile
from scheduler.jobs.model_import.trial import ChatTrial, TrialCheckError, TrialReport
from scheduler.jobs.ports import JobContext, JobError
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.models_repository import ModelsRepository, is_usable_base
from shared.domain.gpu_budget import BASE_SIZE_BYTES_KEY, MEASURED_GPU_MEMORY_KEY
from shared.domain.jobs import MODEL_IMPORT_STEPS, JobKind, JobStatus, ModelImportStep
from shared.domain.models import (
    ModelFormat,
    ModelKind,
    ModelStatus,
    OriginKind,
    is_chat_servable,
)
from shared.ports.data_storage import DataStorage
from shared.storage.keys import InvalidStorageKeyError, StorageKey, model_file_key

logger = logging.getLogger(__name__)

_PAYLOAD_MODEL_ID = "model_id"
_CANCELLED_DETAIL = "import_cancelled"
_PROGRESS_INTERVAL_SECONDS = 1.0
_NON_COMMERCIAL = re.compile(r"non[\s_-]?commercial|(^|[\s_-])nc([\s_-]|$)", re.IGNORECASE)

# 단계가 시작될 때의 전체 진행 정도. 받기와 확인이 시간의 대부분을 씁니다.
_STEP_PROGRESS: dict[ModelImportStep, float] = {
    ModelImportStep.RECEIVE: 0.0,
    ModelImportStep.VERIFY_FILE: 0.5,
    ModelImportStep.RECORD_LICENSE: 0.7,
    ModelImportStep.LINK_PROFILE: 0.72,
    ModelImportStep.TRIAL_LOAD: 0.75,
    ModelImportStep.MEASURE: 0.95,
    ModelImportStep.REGISTER: 0.98,
}


class TrialLauncher(Protocol):
    """모델을 시험 삼아 올려 주는 약속. GPU 관리자가 따릅니다."""

    @property
    def is_configured(self) -> bool:
        """추론 서버의 실행 파일이 설정돼 있는지."""
        ...

    def trial(self, source: ModelSource) -> AbstractAsyncContextManager[TrialServer]:
        """
        모델을 시험 삼아 올립니다.

        @param source: 올릴 모델
        @returns 시험 서버의 주소와 실측값
        """
        ...


@dataclass(frozen=True)
class _BaseModel:
    """
    어댑터를 얹을 바탕 모델에서 읽어 둔 값.

    @param storage_key: 바탕 모델 파일의 저장 키
    @param size_bytes: 바탕 모델 파일의 크기
    @param architecture: 바탕 모델의 구조 이름
    @param context_length: 바탕 모델이 받는 최대 컨텍스트 길이
    @param profile_id: 바탕 모델에 연결된 프로필
    """

    storage_key: str
    size_bytes: int | None
    architecture: str | None
    context_length: int | None
    profile_id: str | None


@dataclass
class _ImportState:
    """단계 사이에 넘기는 값."""

    model_id: uuid.UUID
    name: str
    kind: ModelKind
    model_format: ModelFormat
    origin_kind: OriginKind
    origin_ref: str
    key: StorageKey
    base_model_id: uuid.UUID | None = None
    base: _BaseModel | None = None
    facts: FileFacts | None = None
    profile_id: str = DEFAULT_PROFILE_ID
    trial_server: TrialServer | None = None
    trial_report: TrialReport | None = None


class ModelImportHandler:
    """
    모델 가져오기 작업의 처리기.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터
    @param downloader: 주소에서 파일을 받아 오는 구현
    @param launcher: 모델을 시험 삼아 올려 주는 구현(GPU 관리자)
    @param chat_trial: 올린 대화 모델을 시험하는 구현
    @param profiles: 저장소의 프로필을 읽는 함수
    @param clock: 단조 증가 시계
    @param now: 지금 시각(UTC)을 주는 함수
    """

    kind = JobKind.MODEL_IMPORT

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: DataStorage,
        downloader: ModelDownloader,
        launcher: TrialLauncher,
        chat_trial: ChatTrial,
        profiles: Callable[[], Sequence[ModelProfile]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._downloader = downloader
        self._launcher = launcher
        self._chat_trial = chat_trial
        self._profiles = profiles if profiles is not None else _load_all_profiles
        self._clock = clock
        self._now = now

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        """
        가져오기의 일곱 단계를 차례로 수행합니다.

        @param job: 작업의 손잡이
        @returns 작업에 남길 결과(모델 번호, 크기, 프로필)
        @raises JobError 어느 단계에서든 실패했을 때
        """
        state = await self._load_state(job)

        await self._enter(job, ModelImportStep.RECEIVE)
        await self._receive(job, state)

        await self._enter(job, ModelImportStep.VERIFY_FILE)
        await self._set_status(state.model_id, ModelStatus.VERIFYING)
        await self._verify_file(job, state)

        await self._enter(job, ModelImportStep.RECORD_LICENSE)
        await self._record_license(job, state)

        await self._enter(job, ModelImportStep.LINK_PROFILE)
        await self._link_profile(job, state)

        await self._enter(job, ModelImportStep.TRIAL_LOAD)
        await self._trial_load(job, state)

        await self._enter(job, ModelImportStep.MEASURE)
        await self._measure(state)

        await self._enter(job, ModelImportStep.REGISTER)
        await self._set_status(state.model_id, ModelStatus.AVAILABLE)
        logger.info("모델을 등록했습니다: %s (%s)", state.model_id, state.name)

        size_bytes = state.facts.size_bytes if state.facts is not None else None
        return {
            "model_id": str(state.model_id),
            "size_bytes": size_bytes,
            "profile_id": state.profile_id,
        }

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """
        끝까지 가지 못한 가져오기를 등록부에 실패로 남기고, 받다 만 조각을 버립니다.

        @param job: 작업의 손잡이
        @param status: 끝난 상태(실패, 취소)
        @param error_code: 실패한 이유의 부호
        """
        model_id = _model_id_of(job)
        if model_id is None:
            return

        detail = error_code or "job_failed"
        if status is JobStatus.CANCELLED:
            detail = _CANCELLED_DETAIL

        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(model_id)
            if row is None:
                return
            # 이미 등록을 마친 모델은 건드리지 않습니다.
            if row.status != ModelStatus.AVAILABLE.value:
                await models.set_status(model_id, ModelStatus.FAILED, detail)
            key = model_file_key(str(model_id), row.model_format)

        await self._downloader.discard_partial(key)

    # ── 단계 ─────────────────────────────────────────────

    @staticmethod
    async def _enter(job: JobContext, step: ModelImportStep) -> None:
        """단계에 들어섰음을 적습니다. 취소 요청이 있으면 여기서 멈춥니다."""
        await job.enter_step(step.value, progress=_STEP_PROGRESS[step])

    async def _load_state(self, job: JobContext) -> _ImportState:
        """작업의 값에서 모델을 찾아 단계 사이에 넘길 값을 만듭니다."""
        model_id = _model_id_of(job)
        if model_id is None:
            raise JobError("import_payload_invalid", "작업에 모델 번호가 없습니다")

        async with session_scope(self._session_factory) as session:
            row = await ModelsRepository(session).get(model_id)
            if row is None:
                raise JobError("model_not_found", "가져올 모델이 등록부에 없습니다")
            model_format = ModelFormat(row.model_format)
            return _ImportState(
                model_id=model_id,
                name=row.name,
                kind=ModelKind(row.kind),
                model_format=model_format,
                origin_kind=OriginKind(row.origin_kind),
                origin_ref=row.origin_ref,
                key=model_file_key(str(model_id), model_format.value),
                base_model_id=row.base_model_id,
            )

    async def _receive(self, job: JobContext, state: _ImportState) -> None:
        """1) 받기: 주소에서 내려받거나, 화면이 올린 파일이 있는지 확인합니다."""
        if state.origin_kind is not OriginKind.URL:
            if await self._storage.stat(state.key) is None:
                raise JobError("file_missing", "올린 파일이 Data Storage에 없습니다")
            return

        # 받은 양은 정해진 간격으로만 적습니다. 조각마다 DB에 쓰지 않습니다.
        receive_span = _STEP_PROGRESS[ModelImportStep.VERIFY_FILE]
        report = _Throttle(self._clock)

        async def on_progress(received: int, total: int | None) -> None:
            job.raise_if_cancelled()
            if not report.is_due():
                return
            fraction = received / total if total else 0.0
            await job.report_progress(min(fraction, 1.0) * receive_span)

        try:
            stored = await self._downloader.download(
                state.origin_ref, state.key, on_progress=on_progress
            )
        except DownloadError as error:
            detail = "모델 파일을 내려받지 못했습니다"
            if error.status_code is not None:
                detail = f"{detail}(상태 코드 {error.status_code})"
            raise JobError(error.code, detail) from error

        await self._update(state.model_id, storage_key=str(state.key), size_bytes=stored.size_bytes)

    async def _verify_file(self, job: JobContext, state: _ImportState) -> None:
        """2) 확인: 형식을 가리고 체크섬, 크기, 양자화를 등록부에 적습니다."""
        stored = await self._storage.stat(state.key)
        total = stored.size_bytes if stored is not None else 0
        start = _STEP_PROGRESS[ModelImportStep.VERIFY_FILE]
        span = _STEP_PROGRESS[ModelImportStep.RECORD_LICENSE] - start
        report = _Throttle(self._clock)

        async def on_progress(read_bytes: int) -> None:
            job.raise_if_cancelled()
            if not report.is_due():
                return
            fraction = read_bytes / total if total else 0.0
            await job.report_progress(start + min(fraction, 1.0) * span)

        try:
            facts = await inspect_file(
                self._storage, state.key, state.model_format, on_progress=on_progress
            )
        except FileFormatError as error:
            raise JobError("model_format_mismatch", str(error)) from error
        state.facts = facts
        await self._check_adapter(state)

        fields: dict[str, Any] = {
            "storage_key": str(state.key),
            "size_bytes": facts.size_bytes,
            "checksum_sha256": facts.checksum_sha256,
        }
        # 파일에 적힌 양자화가 있으면 사람이 적은 값보다 그것을 믿습니다.
        if facts.gguf is not None and facts.gguf.quantization is not None:
            fields["quantization"] = facts.gguf.quantization
        await self._update(state.model_id, **fields)
        if facts.gguf is not None:
            await self._merge_json(state.model_id, capabilities={"gguf": facts.gguf.to_record()})
        # 어댑터는 바탕 모델과 함께 올라가므로, GPU 메모리를 어림할 때 쓸 바탕 모델의 크기를 적어 둡니다.
        if state.base is not None and state.base.size_bytes is not None:
            await self._merge_json(
                state.model_id, measurements={BASE_SIZE_BYTES_KEY: state.base.size_bytes}
            )

    async def _check_adapter(self, state: _ImportState) -> None:
        """
        어댑터 파일과 바탕 모델이 서로 맞는지 봅니다. 맞으면 바탕 모델의 값을 읽어 둡니다.

        @raises JobError 대화 모델이라더니 어댑터 파일일 때, 어댑터라더니 어댑터 파일이 아닐 때,
            바탕 모델을 쓸 수 없거나 구조가 다를 때
        """
        gguf = state.facts.gguf if state.facts is not None else None
        if gguf is None:
            return
        if state.kind is not ModelKind.ADAPTER:
            if state.kind is ModelKind.CHAT and gguf.is_adapter:
                raise JobError(
                    "model_is_adapter", "어댑터 파일입니다. 종류를 어댑터로 골라 가져와야 합니다"
                )
            return
        if not gguf.is_adapter:
            raise JobError("adapter_file_invalid", "GGUF 어댑터 파일이 아닙니다")
        # 바탕 모델을 고르지 않은 어댑터는 파일만 간직합니다.
        if state.base_model_id is None:
            return

        base = await self._load_base(state.base_model_id)
        if base is None:
            raise JobError("adapter_base_unavailable", "바탕 모델을 쓸 수 없습니다")
        both_known = gguf.architecture is not None and base.architecture is not None
        if both_known and gguf.architecture != base.architecture:
            raise JobError("adapter_base_mismatch", "어댑터와 바탕 모델의 구조가 다릅니다")
        state.base = base

    async def _load_base(self, base_model_id: uuid.UUID) -> _BaseModel | None:
        """바탕 모델을 읽습니다. 올릴 수 없는 모델(없음, 사용 가능이 아님, GGUF 대화 모델이 아님)이면 None."""
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(base_model_id)
            if row is None or not is_usable_base(row) or row.storage_key is None:
                return None
            profile_id = (await models.get_profile_ids([row.id])).get(row.id)
            gguf = row.capabilities.get("gguf")
            gguf_record: dict[str, Any] = gguf if isinstance(gguf, dict) else {}
            architecture = gguf_record.get("architecture")
            context_length = gguf_record.get("context_length")
            return _BaseModel(
                storage_key=row.storage_key,
                size_bytes=row.size_bytes,
                architecture=architecture if isinstance(architecture, str) else None,
                context_length=context_length if isinstance(context_length, int) else None,
                profile_id=profile_id,
            )

    async def _record_license(self, job: JobContext, state: _ImportState) -> None:
        """3) 라이선스 기록: 적어 낸 값이 없으면 파일의 값을 쓰고, 비상업 조건이면 표시합니다."""
        file_license = state.facts.gguf.license if state.facts and state.facts.gguf else None
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(state.model_id)
            if row is None:
                raise JobError("model_not_found", "가져오는 중에 모델이 지워졌습니다")

            license_name = row.license_name or file_license
            fields: dict[str, Any] = {}
            if license_name != row.license_name:
                fields["license_name"] = license_name
            is_non_commercial = bool(license_name and _NON_COMMERCIAL.search(license_name))
            if is_non_commercial and row.license_commercial_use is None:
                fields["license_commercial_use"] = False
            if fields:
                await models.update_fields(state.model_id, **fields)

        if license_name is None:
            await job.log("라이선스를 알 수 없습니다. 모델 창에서 직접 적어 주세요.")
        elif is_non_commercial:
            await job.log("비상업 조건의 라이선스입니다.", {"license": license_name})

    async def _link_profile(self, job: JobContext, state: _ImportState) -> None:
        """
        4) 프로필 연결: 골라 둔 프로필이 없으면 이름으로 찾고, 없으면 기본 프로필을 씁니다.

        어댑터는 바탕 모델의 프로필을 잇습니다.
        """
        async with session_scope(self._session_factory) as session:
            linked = await ModelsRepository(session).get_profile_ids([state.model_id])
        if state.model_id in linked:
            state.profile_id = linked[state.model_id]
            return

        # 어댑터는 바탕 모델과 같은 입력 형태를 쓰므로 바탕 모델의 프로필을 그대로 잇습니다.
        if state.base is not None:
            state.profile_id = state.base.profile_id or DEFAULT_PROFILE_ID
            await self._save_profile(state)
            await job.log("바탕 모델의 프로필을 연결했습니다.", {"profile_id": state.profile_id})
            return

        gguf = state.facts.gguf if state.facts is not None else None
        names: list[str | None] = [state.name, _file_name_of(state)]
        if gguf is not None:
            names.extend([gguf.name, gguf.basename, gguf.architecture])
        chosen = choose_profile(names, self._profiles())
        state.profile_id = chosen or DEFAULT_PROFILE_ID
        await self._save_profile(state)

        if chosen is None:
            await job.log(
                "맞는 프로필이 없어 기본 프로필을 연결했습니다. 도구 호출은 꺼져 있습니다."
            )
        else:
            await job.log("프로필을 연결했습니다.", {"profile_id": chosen})

    async def _save_profile(self, state: _ImportState) -> None:
        """정한 프로필을 등록부에 연결합니다."""
        async with session_scope(self._session_factory) as session:
            await ModelsRepository(session).link_profile(state.model_id, state.profile_id)

    async def _trial_load(self, job: JobContext, state: _ImportState) -> None:
        """
        5) 시험 적재: 대화 모델을 GPU에 올려 한국어 대화, 입력 형태, 도구 호출을 시험합니다.

        어댑터는 바탕 모델과 함께 올려 같은 시험을 합니다.
        """
        can_serve = is_chat_servable(
            state.kind, state.model_format, has_base=state.base is not None
        )
        if not can_serve:
            # 음성 모델의 시험 적재는 해당 엔진 서버가 들어오는 단계에서 더합니다.
            await job.log("이 종류의 모델은 시험 적재를 건너뜁니다.", {"kind": state.kind.value})
            return
        if not self._launcher.is_configured:
            raise JobError(
                "engine_not_configured",
                "추론 서버의 실행 파일이 설정되지 않아 시험 적재를 할 수 없습니다",
            )

        profile = load_profile_or_default(state.profile_id)
        source = self._trial_source(state, profile)

        try:
            async with self._launcher.trial(source) as server:
                job.raise_if_cancelled()
                state.trial_server = server
                state.trial_report = await self._chat_trial.run(
                    server.base_url, profile, source.model_id
                )
        except EngineNotConfiguredError as error:
            raise JobError("engine_not_configured", "추론 서버가 설정되지 않았습니다") from error
        except TrialLoadError as error:
            raise JobError(error.code, "모델을 시험 삼아 올리지 못했습니다") from error
        except InvalidStorageKeyError as error:
            raise JobError("file_missing", "모델 파일의 저장 키가 맞지 않습니다") from error
        except TrialCheckError as error:
            raise JobError(error.code, "모델이 시험을 통과하지 못했습니다") from error

    @staticmethod
    def _trial_source(state: _ImportState, profile: ModelProfile) -> ModelSource:
        """시험 삼아 올릴 모델을 정합니다. 컨텍스트는 파일이 받는 길이를 넘지 않게 줄입니다."""
        context_size = profile.context.operating
        gguf = state.facts.gguf if state.facts is not None else None
        if gguf is not None and gguf.context_length is not None:
            context_size = min(context_size, gguf.context_length)
        if state.base is None:
            return ModelSource(
                model_id=str(state.model_id), storage_key=str(state.key), context_size=context_size
            )

        # 어댑터: 바탕 모델의 파일을 올리고 그 위에 어댑터를 얹습니다.
        if state.base.context_length is not None:
            context_size = min(context_size, state.base.context_length)
        return ModelSource(
            model_id=str(state.model_id),
            storage_key=state.base.storage_key,
            context_size=context_size,
            adapter_storage_key=str(state.key),
        )

    async def _measure(self, state: _ImportState) -> None:
        """6) 측정: 시험 적재에서 잰 GPU 메모리, 올리는 시간, 초당 토큰 수를 등록부에 적습니다."""
        server, report = state.trial_server, state.trial_report
        if server is None or report is None:
            return

        measurements: dict[str, Any] = {
            "load_seconds": round(server.load_seconds, 1),
            "measured_at": self._now().isoformat(),
        }
        if server.gpu_memory_mb is not None:
            measurements[MEASURED_GPU_MEMORY_KEY] = server.gpu_memory_mb
        if report.tokens_per_second is not None:
            measurements["tokens_per_second"] = report.tokens_per_second
        capabilities = {
            "korean_chat": report.korean_chat,
            "input_shape": report.input_shape,
            "tool_call": report.tool_call,
        }
        await self._merge_json(state.model_id, measurements=measurements, capabilities=capabilities)

    # ── 등록부 고치기 ─────────────────────────────────────────

    async def _set_status(self, model_id: uuid.UUID, status: ModelStatus) -> None:
        async with session_scope(self._session_factory) as session:
            await ModelsRepository(session).set_status(model_id, status)

    async def _update(self, model_id: uuid.UUID, **fields: Any) -> None:
        async with session_scope(self._session_factory) as session:
            await ModelsRepository(session).update_fields(model_id, **fields)

    async def _merge_json(self, model_id: uuid.UUID, **columns: dict[str, Any]) -> None:
        """실측값이나 지원 기능에 새 값을 더합니다. 이미 있는 다른 값은 그대로 둡니다."""
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(model_id)
            if row is None:
                raise JobError("model_not_found", "가져오는 중에 모델이 지워졌습니다")
            merged = {
                column: {**getattr(row, column), **values} for column, values in columns.items()
            }
            await models.update_fields(model_id, **merged)


class _Throttle:
    """정해진 간격에 한 번만 참을 내주는 가리개."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._last = clock()

    def is_due(self) -> bool:
        """마지막으로 참을 낸 뒤 간격이 지났는지."""
        now = self._clock()
        if now - self._last < _PROGRESS_INTERVAL_SECONDS:
            return False
        self._last = now
        return True


def _file_name_of(state: _ImportState) -> str:
    """출처에서 파일 이름만 꺼냅니다. 주소면 경로의 마지막 조각입니다."""
    if state.origin_kind is not OriginKind.URL:
        return state.origin_ref
    return urlsplit(state.origin_ref).path.rsplit("/", 1)[-1]


def _model_id_of(job: JobContext) -> uuid.UUID | None:
    """작업의 값에서 모델 번호를 꺼냅니다."""
    raw = job.payload.get(_PAYLOAD_MODEL_ID)
    if not isinstance(raw, str):
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _load_all_profiles() -> list[ModelProfile]:
    """저장소의 프로필을 모두 읽습니다."""
    return [load_profile(profile_id) for profile_id in list_profile_ids()]


# 단계의 진행 값이 단계 목록과 어긋나면 화면의 순번이 틀어지므로 시작할 때 확인합니다.
if set(_STEP_PROGRESS) != set(MODEL_IMPORT_STEPS):
    raise RuntimeError("가져오기 단계의 진행 값이 단계 목록과 다릅니다")
