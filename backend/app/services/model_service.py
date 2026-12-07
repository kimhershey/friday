"""
@file model_service.py
@description 모델 관리(SVC-MODEL-02) — 모델 등록부를 읽고, 가져오기 작업을 등록합니다(EX-04).
@module backend.app.services.model_service

가져오기는 오래 걸리므로 여기서는 등록부에 "가져오는 중"으로 적고 작업만 큐에 넣습니다(규칙 4).
내려받기, 확인, 시험 적재, 측정은 작업 실행기가 맡습니다. 파일은 Data Storage에 두고
등록부에는 저장 키만 남깁니다(규칙 6).
"""

import logging
import uuid
from collections.abc import Callable, Mapping, Sequence

from fastapi import status
from sqlalchemy.exc import IntegrityError

from backend.app.core.errors import ApiError
from backend.app.schemas.models import (
    ImportFromUrlBody,
    ImportProgressView,
    LicenseView,
    ModelList,
    ModelView,
    ProfileList,
    SlotUse,
    UploadRequestBody,
)
from harness.engines.profile_loader import list_profile_ids
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.eval_run_repository import EvalRunRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository, is_usable_base
from shared.db.tables.jobs import JobRow
from shared.db.tables.models import ModelRow
from shared.domain.gpu_budget import BudgetModel, estimate_memory
from shared.domain.jobs import MODEL_IMPORT_STEPS, JobKind, model_import_step_number
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode
from shared.ports.data_storage import DataStorage
from shared.storage.keys import InvalidStorageKeyError, StorageKey

logger = logging.getLogger(__name__)

# 가져오기 작업의 payload에서 모델 번호를 적는 이름.
IMPORT_PAYLOAD_MODEL_ID = "model_id"

_IMPORTING_STATUSES = (ModelStatus.IMPORTING.value, ModelStatus.VERIFYING.value)


def to_budget_model(row: ModelRow) -> BudgetModel:
    """등록부의 모델을 GPU 예산 셈에 넣는 값으로 바꿉니다."""
    return BudgetModel(
        model_id=str(row.id), size_bytes=row.size_bytes, measurements=row.measurements
    )


def _progress_view(job: JobRow | None) -> ImportProgressView | None:
    """가져오기 작업을 화면용 진행 값으로 바꿉니다."""
    if job is None:
        return None
    return ImportProgressView(
        job_id=job.id,
        step=job.step,
        step_number=model_import_step_number(job.step),
        step_count=len(MODEL_IMPORT_STEPS),
        progress=job.progress,
        cancel_requested=job.cancel_requested,
    )


def build_model_view(
    row: ModelRow,
    *,
    profile_id: str | None,
    job: JobRow | None,
    usage: Sequence[tuple[str, str]],
) -> ModelView:
    """
    등록부의 줄을 화면용 모델로 바꿉니다. 저장 키는 내보내지 않습니다.

    @param row: 등록부의 모델
    @param profile_id: 연결된 프로필의 이름
    @param job: 끝나지 않은 가져오기 작업
    @param usage: 꽂혀 있는 자리의 (운영 모드, 자리 이름)
    """
    # 크기를 아직 모르면(내려받기 전) 메모리도 비워 둡니다.
    memory_mb: int | None = None
    memory_is_estimated = False
    need = estimate_memory(to_budget_model(row))
    if row.size_bytes is not None or not need.is_estimated:
        memory_mb = need.megabytes
        memory_is_estimated = need.is_estimated

    return ModelView(
        id=row.id,
        name=row.name,
        version=row.version,
        kind=ModelKind(row.kind),
        model_format=ModelFormat(row.model_format),
        quantization=row.quantization,
        size_bytes=row.size_bytes,
        memory_mb=memory_mb,
        memory_is_estimated=memory_is_estimated,
        status=ModelStatus(row.status),
        status_detail=row.status_detail,
        license=LicenseView(
            name=row.license_name,
            commercial_use=row.license_commercial_use,
            shareable=row.license_shareable,
        ),
        origin_kind=OriginKind(row.origin_kind),
        origin_ref=row.origin_ref,
        base_model=row.base_model,
        base_model_id=row.base_model_id,
        dataset_version=row.dataset_version,
        profile_id=profile_id,
        capabilities=dict(row.capabilities),
        measurements=dict(row.measurements),
        import_progress=_progress_view(job),
        in_use=[
            SlotUse(operating_mode=OperatingMode(operating_mode), slot=slot)
            for operating_mode, slot in usage
        ],
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _jobs_by_model(jobs: Sequence[JobRow]) -> dict[str, JobRow]:
    """끝나지 않은 가져오기 작업을 모델 번호로 찾을 수 있게 모읍니다."""
    by_model: dict[str, JobRow] = {}
    for job in jobs:
        model_id = job.payload.get(IMPORT_PAYLOAD_MODEL_ID)
        if isinstance(model_id, str):
            by_model[model_id] = job
    return by_model


def _base_name(body: ImportFromUrlBody | UploadRequestBody, base: ModelRow | None) -> str | None:
    """등록부에 적을 기반 모델의 이름. 적어 낸 이름이 없으면 바탕 모델의 이름을 씁니다."""
    if body.base_model is not None or base is None:
        return body.base_model
    return base.name


def _names_of(rows: Sequence[ModelRow]) -> str:
    """모델의 이름을 쉼표로 이어 적습니다."""
    return ", ".join(row.name for row in rows)


def _not_found(model_id: uuid.UUID) -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "model_not_found", f"없는 모델입니다: {model_id}")


class ModelService:
    """
    모델 등록부 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터
    @param profile_ids: 저장소에 있는 프로필의 이름을 내주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: DataStorage,
        profile_ids: Callable[[], Sequence[str]] = list_profile_ids,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._profile_ids = profile_ids

    # ── 읽기 ─────────────────────────────────────────────

    async def list_models(self) -> ModelList:
        """등록부의 모델을 새로 등록한 것부터 내줍니다."""
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            rows = await models.list_all()
            profile_ids = await models.get_profile_ids([row.id for row in rows])
            usage = await models.find_slot_usage()
            jobs = _jobs_by_model(
                await JobsRepository(session).list_unfinished(JobKind.MODEL_IMPORT)
            )

            items = [
                build_model_view(
                    row,
                    profile_id=profile_ids.get(row.id),
                    job=jobs.get(str(row.id)),
                    usage=usage.get(row.id, ()),
                )
                for row in rows
            ]
        return ModelList(items=items)

    async def get_model(self, model_id: uuid.UUID) -> ModelView:
        """
        모델 하나를 내줍니다.

        @raises ApiError 없는 모델일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(model_id)
            if row is None:
                raise _not_found(model_id)

            profile_ids = await models.get_profile_ids([row.id])
            usage = await models.find_slot_usage()
            jobs = _jobs_by_model(
                await JobsRepository(session).list_unfinished(JobKind.MODEL_IMPORT)
            )
            return build_model_view(
                row,
                profile_id=profile_ids.get(row.id),
                job=jobs.get(str(row.id)),
                usage=usage.get(row.id, ()),
            )

    def list_profiles(self) -> ProfileList:
        """모델에 연결할 수 있는 프로필의 이름을 내줍니다."""
        return ProfileList(items=sorted(self._profile_ids()))

    # ── 가져오기 ───────────────────────────────────────────

    async def import_from_url(self, body: ImportFromUrlBody) -> ModelView:
        """
        주소에서 모델을 가져오는 작업을 등록합니다. 내려받기는 작업 실행기가 합니다.

        @param body: 모델의 이름과 종류, 주소, 라이선스
        @returns "가져오는 중"으로 등록된 모델
        @raises ApiError 같은 이름과 버전이 이미 있거나(409) 없는 프로필일 때(422)
        """
        self._ensure_profile_exists(body.profile_id)
        base = await self._resolve_base(body)
        row = ModelRow(
            name=body.name,
            version=body.version,
            kind=body.kind.value,
            model_format=body.model_format.value,
            quantization=body.quantization,
            license_name=body.license_name,
            license_commercial_use=body.license_commercial_use,
            license_shareable=body.license_shareable,
            origin_kind=OriginKind.URL.value,
            origin_ref=body.url,
            base_model=_base_name(body, base),
            base_model_id=base.id if base is not None else None,
            dataset_version=body.dataset_version,
            status=ModelStatus.IMPORTING.value,
        )
        model_id = await self._register(row, profile_id=body.profile_id)

        # 작업은 모델이 등록된 뒤에 큐에 넣습니다.
        async with session_scope(self._session_factory) as session:
            await JobsRepository(session).create(
                JobKind.MODEL_IMPORT,
                {IMPORT_PAYLOAD_MODEL_ID: str(model_id), "source": OriginKind.URL.value},
            )
        logger.info("모델 가져오기를 등록했습니다: %s (주소)", model_id)
        return await self.get_model(model_id)

    async def register_upload(self, body: UploadRequestBody) -> uuid.UUID:
        """
        올릴 파일의 모델을 "가져오는 중"으로 등록합니다. 작업은 파일을 다 받은 뒤에 큐에 넣습니다.

        @param body: 모델의 이름과 종류, 파일 이름과 크기, 라이선스
        @returns 등록된 모델의 번호
        @raises ApiError 같은 이름과 버전이 이미 있거나(409) 없는 프로필일 때(422)
        """
        self._ensure_profile_exists(body.profile_id)
        origin_kind = OriginKind.LOCAL_FILE
        if body.external_training:
            origin_kind = OriginKind.EXTERNAL_TRAINING
        base = await self._resolve_base(body)
        row = ModelRow(
            name=body.name,
            version=body.version,
            kind=body.kind.value,
            model_format=body.model_format.value,
            quantization=body.quantization,
            license_name=body.license_name,
            license_commercial_use=body.license_commercial_use,
            license_shareable=body.license_shareable,
            origin_kind=origin_kind.value,
            origin_ref=body.file_name,
            base_model=_base_name(body, base),
            base_model_id=base.id if base is not None else None,
            dataset_version=body.dataset_version,
            status=ModelStatus.IMPORTING.value,
        )
        return await self._register(row, profile_id=body.profile_id)

    async def cancel_import(self, model_id: uuid.UUID) -> ModelView:
        """
        가져오기를 멈춥니다. 실행 중인 작업은 단계 사이에 멈추고, 등록부에는 실패로 남습니다.

        @raises ApiError 없는 모델이거나(404) 가져오는 중이 아닐 때(409)
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            jobs = JobsRepository(session)
            row = await models.get(model_id)
            if row is None:
                raise _not_found(model_id)
            if row.status not in _IMPORTING_STATUSES:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "model_not_importing",
                    "가져오는 중인 모델이 아닙니다",
                )

            # 작업이 있으면 취소를 요청하고, 아직 작업이 없으면(올리기 전) 등록부만 고칩니다.
            job = _jobs_by_model(await jobs.list_unfinished(JobKind.MODEL_IMPORT)).get(
                str(model_id)
            )
            if job is not None:
                await jobs.request_cancel(job.id)
            await models.set_status(model_id, ModelStatus.FAILED, "import_cancelled")
        return await self.get_model(model_id)

    async def cancel_job(self, payload: Mapping[str, object]) -> None:
        """
        작업 창에서 가져오기 작업을 취소할 때, 그 작업이 가져오던 모델의 가져오기를 멈춥니다.
        모델 창의 "가져오기 취소"와 같은 길이라 등록부에도 실패로 남습니다.

        @param payload: 작업에 넘긴 값(가져오던 모델의 번호가 들어 있음)
        """
        raw = payload.get(IMPORT_PAYLOAD_MODEL_ID)
        try:
            model_id = uuid.UUID(str(raw))
        except ValueError:
            return
        try:
            await self.cancel_import(model_id)
        except ApiError:
            # 모델이 이미 지워졌거나 가져오는 중이 아니면 등록부에서 고칠 것이 없습니다.
            return

    # ── 고치기 ────────────────────────────────────────────

    async def link_profile(self, model_id: uuid.UUID, profile_id: str) -> ModelView:
        """
        모델에 프로필을 연결합니다. 다음 대화부터 그 프로필로 입력을 만듭니다(EX-06).

        @raises ApiError 없는 모델이거나(404) 없는 프로필일 때(422)
        """
        self._ensure_profile_exists(profile_id)
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            if await models.get(model_id) is None:
                raise _not_found(model_id)
            await models.link_profile(model_id, profile_id)
        return await self.get_model(model_id)

    async def archive(self, model_id: uuid.UUID) -> ModelView:
        """
        모델을 보관으로 돌립니다. 파일은 그대로 두고 자리에 넣을 수 없게만 합니다.

        @raises ApiError 없는 모델(404), 자리에 꽂혀 있거나 사용 가능 상태가 아닐 때(409)
        """
        await self._change_status(
            model_id, expected=ModelStatus.AVAILABLE, target=ModelStatus.ARCHIVED
        )
        return await self.get_model(model_id)

    async def restore(self, model_id: uuid.UUID) -> ModelView:
        """
        보관한 모델을 다시 사용 가능으로 돌립니다.

        @raises ApiError 없는 모델(404), 보관 상태가 아닐 때(409)
        """
        await self._change_status(
            model_id, expected=ModelStatus.ARCHIVED, target=ModelStatus.AVAILABLE
        )
        return await self.get_model(model_id)

    async def delete_model(self, model_id: uuid.UUID) -> None:
        """
        모델을 등록부와 Data Storage에서 지웁니다.

        @raises ApiError 없는 모델(404), 자리에 꽂혀 있거나 가져오는 중이거나 이 모델을 바탕으로
            쓰는 어댑터가 있을 때(409)
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(model_id)
            if row is None:
                raise _not_found(model_id)
            await self._ensure_not_in_use(models, model_id)

            # 어댑터는 바탕 모델의 파일 없이는 올릴 수 없으므로, 어댑터를 먼저 지우게 합니다.
            adapters = await models.list_adapters_of(model_id)
            if adapters:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "model_has_adapters",
                    "이 모델을 바탕으로 쓰는 어댑터가 있습니다. 어댑터를 먼저 지워야 합니다",
                    data={"adapters": _names_of(adapters)},
                )

            # 작업이 파일을 쓰는 중에 지우지 않도록, 끝나지 않은 가져오기가 있으면 먼저 멈추게 합니다.
            unfinished = await JobsRepository(session).list_unfinished(JobKind.MODEL_IMPORT)
            if str(model_id) in _jobs_by_model(unfinished):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "model_importing",
                    "가져오는 중인 모델은 먼저 가져오기를 멈춘 뒤에 지울 수 있습니다",
                )
            # 평가하는 중에는 시험 서버가 파일을 읽고 있으므로, 평가를 먼저 멈추게 합니다.
            if await EvalRunRepository(session).has_running(model_id):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "model_evaluating",
                    "평가하는 중인 모델은 먼저 평가를 멈춘 뒤에 지울 수 있습니다",
                )
            storage_key = row.storage_key
            await models.delete(model_id)

        # 등록부에서 지운 뒤에 파일을 지웁니다. 파일 지우기가 실패해도 등록부는 되살리지 않습니다.
        await self._delete_file(model_id, storage_key)

    # ── 안쪽 ─────────────────────────────────────────────

    def _ensure_profile_exists(self, profile_id: str | None) -> None:
        """프로필을 골랐다면 저장소에 있는 이름인지 확인합니다."""
        if profile_id is None or profile_id in self._profile_ids():
            return
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "profile_not_found",
            f"없는 프로필입니다: {profile_id}",
        )

    async def _resolve_base(self, body: ImportFromUrlBody | UploadRequestBody) -> ModelRow | None:
        """
        어댑터를 얹을 바탕 모델을 확인하고 읽습니다.

        @param body: 가져오기 요청
        @returns 바탕 모델. GGUF 어댑터가 아니면 None
        @raises ApiError GGUF 어댑터인데 바탕 모델을 적지 않았거나, GGUF 어댑터가 아닌데 적었거나,
            없는 모델일 때(422), 바탕으로 쓸 수 없는 모델일 때(409)
        """
        is_gguf_adapter = body.kind is ModelKind.ADAPTER and body.model_format is ModelFormat.GGUF
        if not is_gguf_adapter:
            if body.base_model_id is None:
                return None
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "base_model_not_for_kind",
                "바탕 모델은 GGUF 어댑터를 가져올 때만 고릅니다",
            )
        if body.base_model_id is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "adapter_base_required",
                "GGUF 어댑터는 함께 올릴 바탕 모델을 골라야 합니다",
            )

        async with session_scope(self._session_factory) as session:
            base = await ModelsRepository(session).get(body.base_model_id)
        if base is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "base_model_not_found",
                f"없는 바탕 모델입니다: {body.base_model_id}",
            )
        if not is_usable_base(base):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "base_model_unusable",
                "사용 가능한 GGUF 대화 모델만 바탕 모델로 쓸 수 있습니다",
                data={"kind": base.kind, "status": base.status},
            )
        return base

    async def _register(self, row: ModelRow, *, profile_id: str | None) -> uuid.UUID:
        """모델을 등록부에 더하고 프로필을 연결합니다."""
        try:
            async with session_scope(self._session_factory) as session:
                models = ModelsRepository(session)
                if await models.find_by_name(row.name, row.version) is not None:
                    raise self._name_taken()
                added = await models.add(row)
                if profile_id is not None:
                    await models.link_profile(added.id, profile_id)
                return added.id
        except IntegrityError as error:
            # 확인과 추가 사이에 같은 이름이 들어온 경우입니다.
            raise self._name_taken() from error

    @staticmethod
    def _name_taken() -> ApiError:
        return ApiError(
            status.HTTP_409_CONFLICT,
            "model_name_taken",
            "같은 이름과 버전의 모델이 이미 있습니다",
        )

    @staticmethod
    async def _ensure_not_in_use(models: ModelsRepository, model_id: uuid.UUID) -> None:
        """자리에 꽂혀 있는 모델이면 막습니다."""
        usage = (await models.find_slot_usage()).get(model_id, [])
        if not usage:
            return
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "model_in_use",
            "자리에 꽂혀 있는 모델입니다. 자리에서 먼저 빼야 합니다",
            data={"slots": ", ".join(f"{mode}/{slot}" for mode, slot in usage)},
        )

    @staticmethod
    async def _ensure_no_adapter_in_use(models: ModelsRepository, model_id: uuid.UUID) -> None:
        """이 모델을 바탕으로 쓰는 어댑터가 자리에 꽂혀 있으면 막습니다."""
        usage = await models.find_slot_usage()
        in_use = [
            adapter for adapter in await models.list_adapters_of(model_id) if adapter.id in usage
        ]
        if not in_use:
            return
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "adapter_in_use",
            "이 모델을 바탕으로 쓰는 어댑터가 자리에 꽂혀 있습니다. 자리에서 먼저 빼야 합니다",
            data={"adapters": _names_of(in_use)},
        )

    async def _change_status(
        self, model_id: uuid.UUID, *, expected: ModelStatus, target: ModelStatus
    ) -> None:
        """모델의 상태가 기대한 값일 때만 바꿉니다."""
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            row = await models.get(model_id)
            if row is None:
                raise _not_found(model_id)
            if row.status != expected.value:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "model_status_conflict",
                    f"지금 상태({row.status})에서는 할 수 없습니다",
                    data={"status": row.status},
                )
            if target is ModelStatus.ARCHIVED:
                await self._ensure_not_in_use(models, model_id)
                await self._ensure_no_adapter_in_use(models, model_id)
            await models.set_status(model_id, target)

    async def _delete_file(self, model_id: uuid.UUID, storage_key: str | None) -> None:
        """모델 파일을 Data Storage에서 지웁니다. 실패하면 기록만 남깁니다."""
        if storage_key is None:
            return
        try:
            await self._storage.delete(StorageKey.parse(storage_key))
        except (OSError, InvalidStorageKeyError):
            logger.warning("모델 파일을 지우지 못했습니다: %s", model_id, exc_info=True)
