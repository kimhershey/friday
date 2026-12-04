"""
@file test_model_import_handler.py
@description 모델 가져오기 처리기가 일곱 단계를 거쳐 등록부를 채우고, 실패와 취소를 남기는지 실제 PostgreSQL로 확인합니다.
@module scheduler.tests.test_model_import_handler

작업 실행기를 거쳐 돌리므로 실패한 뒤의 뒷정리(등록부의 실패 표시, 받다 만 조각 버리기)까지 함께 봅니다.
내려받기, 시험 적재, 대화 시험은 가짜로 바꿔 끼웁니다.
"""

import contextlib
import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from harness.engines.profile import ModelProfile
from scheduler.gpu.manager import TrialLoadError, TrialServer
from scheduler.gpu.plan import ModelSource
from scheduler.jobs.model_import.download import DownloadError, DownloadProgress, part_key
from scheduler.jobs.model_import.handler import ModelImportHandler
from scheduler.jobs.model_import.trial import TrialCheckError, TrialReport
from scheduler.jobs.runner import JobRunner
from scheduler.tests.fakes import ManualClock, build_gguf
from shared.config.settings import JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.jobs import JobRow
from shared.db.tables.models import ModelRow
from shared.domain.gpu_budget import BASE_SIZE_BYTES_KEY, MEASURED_GPU_MEMORY_KEY
from shared.domain.jobs import (
    MODEL_IMPORT_STEPS,
    JobEventKind,
    JobKind,
    JobStatus,
)
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.ports.data_storage import StoredObject
from shared.storage.keys import StorageKey, model_file_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_URL = "https://models.example/files/gemma-4-31b-it-Q4_K_M.gguf"
_NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
_BASE_SIZE_BYTES = 20 * 1024 * 1024 * 1024
_GGUF = build_gguf(
    {
        "general.architecture": "gemma3",
        "general.name": "Gemma 4 31B It",
        "general.basename": "gemma-4",
        "general.license": "apache-2.0",
        "general.file_type": 15,
        "gemma3.context_length": 4096,
        "tokenizer.chat_template": "{{ bos_token }}",
    },
    tail=b"\x00" * 256,
)
_ADAPTER_GGUF = build_gguf(
    {
        "general.type": "adapter",
        "general.architecture": "gemma3",
        "general.name": "Friday Tuned",
        "adapter.type": "lora",
    },
    tail=b"\x00" * 64,
)
_TRIAL_SERVER = TrialServer(
    base_url="http://127.0.0.1:8109", load_seconds=12.34, gpu_memory_mb=21000
)
_TRIAL_REPORT = TrialReport(
    korean_chat=True, input_shape=True, tool_call=True, tokens_per_second=31.5
)


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


class _Downloader:
    """정해 둔 내용을 저장 키에 넣어 주는 가짜 내려받기."""

    def __init__(self, storage: LocalFileStorage, content: bytes = _GGUF) -> None:
        self._storage = storage
        self.content = content
        self.error: DownloadError | None = None
        self.urls: list[str] = []
        self.discarded: list[StorageKey] = []
        self.before_progress: Any = None

    async def download(
        self, url: str, key: StorageKey, *, on_progress: DownloadProgress
    ) -> StoredObject:
        self.urls.append(url)
        if self.error is not None:
            raise self.error
        # 받는 중인 조각을 먼저 남겨, 취소했을 때 버려지는지 볼 수 있게 합니다.
        await self._storage.write_stream(part_key(key), _chunks(self.content[:8]))
        if self.before_progress is not None:
            await self.before_progress()
        await on_progress(len(self.content), len(self.content))
        await self._storage.delete(part_key(key))
        return await self._storage.write_stream(key, _chunks(self.content))

    async def discard_partial(self, key: StorageKey) -> None:
        self.discarded.append(key)
        await self._storage.delete(part_key(key))


class _Launcher:
    """시험 서버를 띄운 척하는 가짜 GPU 관리자."""

    def __init__(self) -> None:
        self.configured = True
        self.error: Exception | None = None
        self.sources: list[ModelSource] = []
        self.active = 0

    @property
    def is_configured(self) -> bool:
        return self.configured

    @contextlib.asynccontextmanager
    async def trial(self, source: ModelSource) -> AsyncIterator[TrialServer]:
        self.sources.append(source)
        if self.error is not None:
            raise self.error
        self.active += 1
        try:
            yield _TRIAL_SERVER
        finally:
            self.active -= 1


class _ChatTrial:
    """정해 둔 결과를 내주는 가짜 대화 시험."""

    def __init__(self) -> None:
        self.error: TrialCheckError | None = None
        self.calls: list[tuple[str, str, str]] = []

    async def run(self, base_url: str, profile: ModelProfile, model_alias: str) -> TrialReport:
        self.calls.append((base_url, profile.id, model_alias))
        if self.error is not None:
            raise self.error
        return _TRIAL_REPORT


class _Rig:
    """처리기와 가짜 준비물을 한데 묶은 시험대."""

    def __init__(self, session_factory: SessionFactory, storage_root: Path) -> None:
        self.session_factory = session_factory
        self.storage = LocalFileStorage(storage_root)
        self.downloader = _Downloader(self.storage)
        self.launcher = _Launcher()
        self.chat_trial = _ChatTrial()
        self.clock = ManualClock()
        handler = ModelImportHandler(
            session_factory=session_factory,
            storage=self.storage,
            downloader=self.downloader,
            launcher=self.launcher,
            chat_trial=self.chat_trial,
            clock=self.clock,
            now=lambda: _NOW,
        )
        self.runner = JobRunner(
            session_factory=session_factory,
            handlers=[handler],
            settings=JobQueueSettings(poll_seconds=0.01, heartbeat_seconds=30, _env_file=None),
        )

    async def add_model(
        self,
        *,
        name: str | None = None,
        kind: ModelKind = ModelKind.CHAT,
        model_format: ModelFormat = ModelFormat.GGUF,
        origin_kind: OriginKind = OriginKind.URL,
        origin_ref: str = _URL,
        license_name: str | None = None,
        profile_id: str | None = None,
        base_model_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """가져오는 중인 모델과 그 가져오기 작업을 등록합니다."""
        async with session_scope(self.session_factory) as session:
            models = ModelsRepository(session)
            model = await models.add(
                ModelRow(
                    name=name or f"import-{uuid.uuid4().hex[:8]}",
                    version="1",
                    kind=kind.value,
                    model_format=model_format.value,
                    origin_kind=origin_kind.value,
                    origin_ref=origin_ref,
                    license_name=license_name,
                    base_model_id=base_model_id,
                    status=ModelStatus.IMPORTING.value,
                )
            )
            if profile_id is not None:
                await models.link_profile(model.id, profile_id)
            await JobsRepository(session).create(
                JobKind.MODEL_IMPORT, {"model_id": str(model.id), "source": origin_kind.value}
            )
            return model.id

    async def add_base(
        self,
        *,
        architecture: str = "gemma3",
        status: ModelStatus = ModelStatus.AVAILABLE,
        profile_id: str | None = "gemma-4",
    ) -> uuid.UUID:
        """이미 등록을 마친 바탕 모델(GGUF 대화 모델)을 넣습니다."""
        async with session_scope(self.session_factory) as session:
            models = ModelsRepository(session)
            base = await models.add(
                ModelRow(
                    name=f"base-{uuid.uuid4().hex[:8]}",
                    version="1",
                    kind=ModelKind.CHAT.value,
                    model_format=ModelFormat.GGUF.value,
                    origin_kind=OriginKind.LOCAL_FILE.value,
                    origin_ref="base.gguf",
                    size_bytes=_BASE_SIZE_BYTES,
                    capabilities={"gguf": {"architecture": architecture, "context_length": 2048}},
                    status=status.value,
                )
            )
            await models.update_fields(
                base.id, storage_key=str(model_file_key(str(base.id), "gguf"))
            )
            if profile_id is not None:
                await models.link_profile(base.id, profile_id)
            return base.id

    async def add_adapter(
        self, base_id: uuid.UUID | None, content: bytes = _ADAPTER_GGUF
    ) -> uuid.UUID:
        """올린 어댑터 파일과 그 가져오기 작업을 등록합니다."""
        adapter_id = await self.add_model(
            kind=ModelKind.ADAPTER,
            origin_kind=OriginKind.EXTERNAL_TRAINING,
            origin_ref="friday-tuned-lora.gguf",
            base_model_id=base_id,
        )
        await self.put_file(adapter_id, content)
        return adapter_id

    async def put_file(self, model_id: uuid.UUID, content: bytes, extension: str = "gguf") -> None:
        """화면이 올린 것처럼 모델 파일을 Data Storage에 넣어 둡니다."""
        await self.storage.write_stream(model_file_key(str(model_id), extension), _chunks(content))

    async def model(self, model_id: uuid.UUID) -> ModelRow:
        async with session_scope(self.session_factory) as session:
            row = await ModelsRepository(session).get(model_id)
            assert row is not None
            return row

    async def profile_of(self, model_id: uuid.UUID) -> str | None:
        async with session_scope(self.session_factory) as session:
            return (await ModelsRepository(session).get_profile_ids([model_id])).get(model_id)

    async def job(self) -> JobRow:
        async with session_scope(self.session_factory) as session:
            jobs = await JobsRepository(session).list_recent(kind=JobKind.MODEL_IMPORT, limit=1)
            return jobs[0]

    async def steps(self) -> list[str]:
        """작업이 들어선 단계를 차례로 내줍니다."""
        job = await self.job()
        async with session_scope(self.session_factory) as session:
            events = await JobsRepository(session).list_events(job.id)
            return [event.message for event in events if event.kind == JobEventKind.STEP.value]


@pytest.fixture
async def rig(db_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[_Rig]:
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
    yield _Rig(session_factory, tmp_path)


async def test_url_import_runs_seven_steps_and_registers_the_model(rig: _Rig) -> None:
    model_id = await rig.add_model(name=f"gemma-4-31b-{uuid.uuid4().hex[:6]}")

    assert await rig.runner.run_once() is True

    # 등록부: 파일의 사실, 라이선스, 실측값이 채워지고 사용 가능이 됩니다.
    model = await rig.model(model_id)
    assert model.status == ModelStatus.AVAILABLE.value
    assert model.storage_key == str(model_file_key(str(model_id), "gguf"))
    assert model.size_bytes == len(_GGUF)
    assert model.checksum_sha256 == hashlib.sha256(_GGUF).hexdigest()
    assert model.quantization == "Q4_K_M"
    assert model.license_name == "apache-2.0"
    assert model.license_commercial_use is None
    assert model.measurements == {
        MEASURED_GPU_MEMORY_KEY: 21000,
        "load_seconds": 12.3,
        "tokens_per_second": 31.5,
        "measured_at": _NOW.isoformat(),
    }
    assert model.capabilities["korean_chat"] is True
    assert model.capabilities["input_shape"] is True
    assert model.capabilities["tool_call"] is True
    assert model.capabilities["gguf"]["architecture"] == "gemma3"

    # 프로필은 이름으로 찾아 연결하고, 시험 서버에는 그 프로필과 모델 번호의 별칭으로 붙습니다.
    assert await rig.profile_of(model_id) == "gemma-4"
    assert rig.chat_trial.calls == [("http://127.0.0.1:8109", "gemma-4", str(model_id))]
    assert rig.launcher.active == 0

    # 작업: 일곱 단계를 차례로 지나고 결과를 남깁니다.
    job = await rig.job()
    assert job.status == JobStatus.SUCCEEDED.value
    assert job.result == {
        "model_id": str(model_id),
        "size_bytes": len(_GGUF),
        "profile_id": "gemma-4",
    }
    assert await rig.steps() == [step.value for step in MODEL_IMPORT_STEPS]
    assert rig.downloader.urls == [_URL]
    assert rig.downloader.discarded == []


async def test_trial_context_is_capped_by_the_context_length_in_the_file(rig: _Rig) -> None:
    model_id = await rig.add_model(name=f"gemma-4-ctx-{uuid.uuid4().hex[:6]}")

    await rig.runner.run_once()

    # 프로필의 운영 길이보다 파일이 받는 길이(4096)가 짧으면 짧은 쪽으로 올립니다.
    source = rig.launcher.sources[0]
    assert source.model_id == str(model_id)
    assert source.storage_key == str(model_file_key(str(model_id), "gguf"))
    assert source.context_size == 4096


async def test_uploaded_file_is_imported_without_downloading(rig: _Rig) -> None:
    model_id = await rig.add_model(origin_kind=OriginKind.LOCAL_FILE, origin_ref="my-model.gguf")
    await rig.put_file(model_id, _GGUF)

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert model.status == ModelStatus.AVAILABLE.value
    assert model.size_bytes == len(_GGUF)
    assert rig.downloader.urls == []


async def test_missing_uploaded_file_fails_the_import(rig: _Rig) -> None:
    model_id = await rig.add_model(origin_kind=OriginKind.LOCAL_FILE, origin_ref="my-model.gguf")

    await rig.runner.run_once()

    model = await rig.model(model_id)
    job = await rig.job()
    assert (model.status, model.status_detail) == (ModelStatus.FAILED.value, "file_missing")
    assert (job.status, job.error_code) == (JobStatus.FAILED.value, "file_missing")


async def test_file_of_another_format_fails_at_verification(rig: _Rig) -> None:
    model_id = await rig.add_model()
    rig.downloader.content = b"<html>not a model</html>" * 10

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert (model.status, model.status_detail) == (
        ModelStatus.FAILED.value,
        "model_format_mismatch",
    )
    assert await rig.steps() == ["receive", "verify_file"]
    assert rig.launcher.sources == []


async def test_unknown_model_gets_default_profile(rig: _Rig) -> None:
    model_id = await rig.add_model(
        origin_kind=OriginKind.LOCAL_FILE, origin_ref="custom-finetune.gguf"
    )
    plain = build_gguf({"general.architecture": "llama", "general.name": "Custom"}, tail=b"\x00")
    await rig.put_file(model_id, plain)

    await rig.runner.run_once()

    assert await rig.profile_of(model_id) == "default"
    assert rig.chat_trial.calls[0][1] == "default"
    # 파일에 라이선스가 없으면 비워 둡니다.
    assert (await rig.model(model_id)).license_name is None


async def test_profile_chosen_before_import_is_kept(rig: _Rig) -> None:
    model_id = await rig.add_model(
        name=f"gemma-4-pick-{uuid.uuid4().hex[:6]}", profile_id="qwen-3.8"
    )

    await rig.runner.run_once()

    assert await rig.profile_of(model_id) == "qwen-3.8"
    assert rig.chat_trial.calls[0][1] == "qwen-3.8"


async def test_written_license_wins_and_non_commercial_is_flagged(rig: _Rig) -> None:
    model_id = await rig.add_model(license_name="CC-BY-NC-4.0")

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert model.license_name == "CC-BY-NC-4.0"
    assert model.license_commercial_use is False


async def test_import_fails_when_inference_server_is_not_configured(rig: _Rig) -> None:
    model_id = await rig.add_model()
    rig.launcher.configured = False

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert (model.status, model.status_detail) == (
        ModelStatus.FAILED.value,
        "engine_not_configured",
    )
    assert rig.launcher.sources == []


@pytest.mark.parametrize("code", ["trial_load_failed", "trial_load_timeout"])
async def test_trial_load_failure_is_recorded_with_its_code(rig: _Rig, code: str) -> None:
    model_id = await rig.add_model()
    rig.launcher.error = TrialLoadError(code)

    await rig.runner.run_once()

    model = await rig.model(model_id)
    job = await rig.job()
    assert (model.status, model.status_detail) == (ModelStatus.FAILED.value, code)
    assert job.error_code == code
    assert rig.chat_trial.calls == []


async def test_model_that_does_not_answer_in_korean_is_not_registered(rig: _Rig) -> None:
    model_id = await rig.add_model()
    rig.chat_trial.error = TrialCheckError("trial_korean_failed")

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert (model.status, model.status_detail) == (ModelStatus.FAILED.value, "trial_korean_failed")
    # 시험 서버는 내려가 있고, 실측값은 적지 않습니다.
    assert rig.launcher.active == 0
    assert model.measurements == {}
    assert (await rig.steps())[-1] == "trial_load"


async def test_non_chat_model_skips_trial_load(rig: _Rig) -> None:
    model_id = await rig.add_model(
        kind=ModelKind.WAKE_WORD,
        model_format=ModelFormat.ONNX,
        origin_kind=OriginKind.LOCAL_FILE,
        origin_ref="friday.onnx",
    )
    await rig.put_file(model_id, b"\x08\x07\x12\x04test", extension="onnx")
    rig.launcher.configured = False

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert model.status == ModelStatus.AVAILABLE.value
    assert model.measurements == {}
    assert rig.launcher.sources == []
    assert await rig.steps() == [step.value for step in MODEL_IMPORT_STEPS]


async def test_an_adapter_is_tried_on_top_of_its_base_model(rig: _Rig) -> None:
    base_id = await rig.add_base()
    adapter_id = await rig.add_adapter(base_id)

    await rig.runner.run_once()

    adapter = await rig.model(adapter_id)
    assert adapter.status == ModelStatus.AVAILABLE.value
    assert await rig.steps() == [step.value for step in MODEL_IMPORT_STEPS]
    # 바탕 모델의 파일을 올리고 어댑터를 얹어 시험합니다. 컨텍스트는 바탕 모델의 파일을 따릅니다.
    assert rig.launcher.sources == [
        ModelSource(
            model_id=str(adapter_id),
            storage_key=str(model_file_key(str(base_id), "gguf")),
            context_size=2048,
            adapter_storage_key=str(model_file_key(str(adapter_id), "gguf")),
        )
    ]
    # 입력 형태가 같으므로 바탕 모델의 프로필을 잇습니다.
    assert await rig.profile_of(adapter_id) == "gemma-4"
    assert rig.chat_trial.calls == [(_TRIAL_SERVER.base_url, "gemma-4", str(adapter_id))]
    # 함께 올린 양을 재서 적고, 잰 값이 없을 때를 위해 바탕 모델의 크기도 적어 둡니다.
    assert adapter.measurements[MEASURED_GPU_MEMORY_KEY] == _TRIAL_SERVER.gpu_memory_mb
    assert adapter.measurements[BASE_SIZE_BYTES_KEY] == _BASE_SIZE_BYTES
    assert adapter.capabilities["gguf"]["type"] == "adapter"


async def test_an_adapter_without_a_base_model_is_only_kept(rig: _Rig) -> None:
    adapter_id = await rig.add_adapter(None)

    await rig.runner.run_once()

    adapter = await rig.model(adapter_id)
    assert adapter.status == ModelStatus.AVAILABLE.value
    assert rig.launcher.sources == []
    assert BASE_SIZE_BYTES_KEY not in adapter.measurements


async def test_a_file_that_is_not_an_adapter_is_refused_as_an_adapter(rig: _Rig) -> None:
    base_id = await rig.add_base()
    adapter_id = await rig.add_adapter(base_id, content=_GGUF)

    await rig.runner.run_once()

    adapter = await rig.model(adapter_id)
    assert (adapter.status, adapter.status_detail) == (
        ModelStatus.FAILED.value,
        "adapter_file_invalid",
    )
    assert rig.launcher.sources == []


async def test_an_adapter_file_is_refused_as_a_chat_model(rig: _Rig) -> None:
    model_id = await rig.add_model(origin_kind=OriginKind.LOCAL_FILE, origin_ref="lora.gguf")
    await rig.put_file(model_id, _ADAPTER_GGUF)

    await rig.runner.run_once()

    model = await rig.model(model_id)
    assert (model.status, model.status_detail) == (ModelStatus.FAILED.value, "model_is_adapter")
    assert rig.launcher.sources == []


async def test_an_adapter_of_another_architecture_is_refused(rig: _Rig) -> None:
    base_id = await rig.add_base(architecture="qwen3")
    adapter_id = await rig.add_adapter(base_id)

    await rig.runner.run_once()

    adapter = await rig.model(adapter_id)
    assert (adapter.status, adapter.status_detail) == (
        ModelStatus.FAILED.value,
        "adapter_base_mismatch",
    )
    assert rig.launcher.sources == []


async def test_an_adapter_whose_base_is_archived_is_refused(rig: _Rig) -> None:
    base_id = await rig.add_base(status=ModelStatus.ARCHIVED)
    adapter_id = await rig.add_adapter(base_id)

    await rig.runner.run_once()

    adapter = await rig.model(adapter_id)
    assert (adapter.status, adapter.status_detail) == (
        ModelStatus.FAILED.value,
        "adapter_base_unavailable",
    )


async def test_download_failure_is_recorded_and_partial_file_discarded(rig: _Rig) -> None:
    model_id = await rig.add_model()
    rig.downloader.error = DownloadError("download_refused", 403)

    await rig.runner.run_once()

    model = await rig.model(model_id)
    job = await rig.job()
    assert (model.status, model.status_detail) == (ModelStatus.FAILED.value, "download_refused")
    assert job.error_code == "download_refused"
    # 기록에는 상태 코드만 남기고 주소는 남기지 않습니다.
    assert job.error_detail is not None
    assert "403" in job.error_detail
    assert "models.example" not in job.error_detail
    assert rig.downloader.discarded == [model_file_key(str(model_id), "gguf")]


async def test_cancel_during_download_marks_the_model_and_drops_the_partial(rig: _Rig) -> None:
    model_id = await rig.add_model()
    key = model_file_key(str(model_id), "gguf")

    async def cancel_now() -> None:
        job = await rig.job()
        async with session_scope(rig.session_factory) as session:
            assert await JobsRepository(session).request_cancel(job.id) is True
        # 진행을 적을 때가 되어야 취소 요청을 읽습니다.
        rig.clock.advance(5)

    rig.downloader.before_progress = cancel_now

    await rig.runner.run_once()

    model = await rig.model(model_id)
    job = await rig.job()
    assert job.status == JobStatus.CANCELLED.value
    assert (model.status, model.status_detail) == (ModelStatus.FAILED.value, "import_cancelled")
    assert await rig.storage.stat(part_key(key)) is None
    assert await rig.storage.stat(key) is None
