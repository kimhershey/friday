"""
@file test_gpu_manager.py
@description GPU 관리자(SCH-GPU)가 자리 배정에 맞게 추론 서버를 올리고 내리는지, 시험 적재가 GPU를 받아 가는지 확인합니다.
@module scheduler.tests.test_gpu_manager

실제 PostgreSQL의 자리 테이블과 가짜 프로세스로 확인합니다. 자리 배정은 다른 테스트와 겹치지 않게
양보 모드를 씁니다.
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.gpu.manager import (
    EngineNotConfiguredError,
    InferenceServerManager,
    ServerState,
    TrialLoadError,
)
from scheduler.gpu.plan import ModelSource
from scheduler.gpu.ports import GpuMemory
from scheduler.tests.fakes import (
    FakeGpuProbe,
    FakeHealthChecker,
    FakeLauncher,
    ManualClock,
    RecordingUnitNotifier,
)
from scheduler.watch.restart_policy import RestartPolicy
from shared.config.settings import EngineLinkSettings, GpuSettings, InferenceServerSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.models import ModelRow
from shared.domain.gpu_budget import MEASURED_GPU_MEMORY_KEY
from shared.domain.models import SLOT_DEFINITIONS, ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode
from shared.storage.keys import model_file_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_MODE = OperatingMode.YIELD
_SERVER_PATH = Path("/opt/llama/llama-server")


class _Rig:
    """관리자와 가짜 준비물을 한데 묶은 시험대."""

    def __init__(
        self, session_factory: SessionFactory, storage_root: Path, *, configured: bool = True
    ) -> None:
        self.session_factory = session_factory
        self.storage = LocalFileStorage(storage_root)
        self.launcher = FakeLauncher()
        self.health = FakeHealthChecker()
        self.probe = FakeGpuProbe()
        self.clock = ManualClock()
        self.notices = RecordingUnitNotifier()
        self.manager = InferenceServerManager(
            session_factory=session_factory,
            storage=self.storage,
            launcher=self.launcher,
            health_checker=self.health,
            probe=self.probe,
            server=InferenceServerSettings(
                llama_server_path=_SERVER_PATH if configured else None,
                load_timeout_seconds=30,
                _env_file=None,
            ),
            link=EngineLinkSettings(_env_file=None),
            gpu=GpuSettings(budget_yield_mb=9216, _env_file=None),
            policy=RestartPolicy(
                min_delay_seconds=5,
                max_delay_seconds=60,
                max_failures=5,
                failure_window_seconds=300,
            ),
            stop_timeout_seconds=1,
            poll_seconds=0.001,
            clock=self.clock,
            mode_reader=self._mode,
            notifier=self.notices,
        )

    async def _mode(self) -> OperatingMode:
        return _MODE

    async def add_model(
        self,
        *,
        memory_mb: int = 4000,
        status: ModelStatus = ModelStatus.AVAILABLE,
        with_file: bool = True,
        profile_id: str | None = None,
        kind: ModelKind = ModelKind.CHAT,
        family: str | None = None,
    ) -> str:
        """등록부에 대화 모델(또는 비전 프로젝터) 하나를 넣습니다. family는 GGUF에 적힌 모델의 이름입니다."""
        async with session_scope(self.session_factory) as session:
            models = ModelsRepository(session)
            model = await models.add(
                ModelRow(
                    name=f"model-{uuid.uuid4().hex[:8]}",
                    version="1",
                    kind=kind.value,
                    model_format=ModelFormat.GGUF.value,
                    origin_kind=OriginKind.LOCAL_FILE.value,
                    origin_ref="model.gguf",
                    capabilities={} if family is None else {"gguf": {"basename": family}},
                    measurements={MEASURED_GPU_MEMORY_KEY: memory_mb},
                    status=status.value,
                )
            )
            model_id = str(model.id)
            if with_file:
                key = str(model_file_key(model_id, "gguf"))
                await models.update_fields(model.id, storage_key=key)
            if profile_id is not None:
                await models.link_profile(model.id, profile_id)
            return model_id

    async def add_adapter(self, base_id: str) -> str:
        """등록부에 바탕 모델이 정해진 GGUF 어댑터 하나를 넣습니다."""
        async with session_scope(self.session_factory) as session:
            models = ModelsRepository(session)
            adapter = await models.add(
                ModelRow(
                    name=f"adapter-{uuid.uuid4().hex[:8]}",
                    version="1",
                    kind=ModelKind.ADAPTER.value,
                    model_format=ModelFormat.GGUF.value,
                    origin_kind=OriginKind.EXTERNAL_TRAINING.value,
                    origin_ref="adapter.gguf",
                    base_model_id=uuid.UUID(base_id),
                    measurements={MEASURED_GPU_MEMORY_KEY: 4100},
                    status=ModelStatus.AVAILABLE.value,
                )
            )
            adapter_id = str(adapter.id)
            key = str(model_file_key(adapter_id, "gguf"))
            await models.update_fields(adapter.id, storage_key=key)
            return adapter_id

    async def set_status(self, model_id: str, status: ModelStatus) -> None:
        async with session_scope(self.session_factory) as session:
            await ModelsRepository(session).set_status(uuid.UUID(model_id), status)

    async def assign(self, slot: str, model_id: str | None) -> None:
        """양보 모드의 자리에 모델을 꽂거나 비웁니다."""
        async with session_scope(self.session_factory) as session:
            await ModelsRepository(session).assign_slot(
                _MODE, slot, uuid.UUID(model_id) if model_id is not None else None, budget={}
            )


@pytest.fixture
async def rig(db_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[_Rig]:
    session_factory = create_session_factory(db_engine)
    test_rig = _Rig(session_factory, tmp_path)
    # 다른 테스트가 남긴 양보 모드의 배정을 비웁니다.
    for definition in SLOT_DEFINITIONS:
        await test_rig.assign(definition.name, None)
    yield test_rig
    await test_rig.manager.stop_all()


def _argument(command: tuple[str, ...], flag: str) -> str:
    return command[command.index(flag) + 1]


async def test_assigned_model_is_loaded_with_alias_port_and_context(
    rig: _Rig, tmp_path: Path
) -> None:
    model_id = await rig.add_model(profile_id="gemma-4")
    await rig.assign("chat_main", model_id)

    await rig.manager.reconcile()
    loading = rig.manager.states()
    await rig.manager.reconcile()

    spec = rig.launcher.specs_of("llama-chat_main")[0]
    assert spec.command[0] == str(_SERVER_PATH)
    assert _argument(spec.command, "--alias") == model_id
    assert _argument(spec.command, "--port") == "8101"
    assert _argument(spec.command, "--host") == "127.0.0.1"
    assert _argument(spec.command, "--ctx-size") == "32768"
    # 파일의 위치는 저장 키에서 풀어 Data Storage 루트 아래를 가리킵니다.
    model_path = Path(_argument(spec.command, "--model"))
    assert model_path.parts[-3:] == ("models", model_id, "model.gguf")
    assert str(model_path).startswith(str(tmp_path))
    assert spec.command[-3:] == ("--n-gpu-layers", "999", "--jinja")
    assert spec.health_url == "http://127.0.0.1:8101/health"
    assert loading == {"chat_main": ServerState.LOADING}
    assert rig.manager.states() == {"chat_main": ServerState.READY}
    assert rig.manager.loaded_model_id("chat_main") == model_id
    # 맞춰진 뒤에는 다시 띄우지 않습니다.
    assert len(rig.launcher.started) == 1


async def test_changing_the_slot_swaps_the_server_and_emptying_stops_it(rig: _Rig) -> None:
    first = await rig.add_model()
    second = await rig.add_model()
    await rig.assign("chat_main", first)
    await rig.manager.reconcile()

    await rig.assign("chat_main", second)
    await rig.manager.reconcile()

    old_process, new_process = rig.launcher.processes_of("llama-chat_main")
    assert old_process.terminated is True
    assert new_process.returncode is None
    assert rig.manager.loaded_model_id("chat_main") == second

    await rig.assign("chat_main", None)
    await rig.manager.reconcile()

    assert rig.launcher.alive() == []
    assert rig.manager.states() == {}


async def test_only_usable_models_within_budget_are_loaded(rig: _Rig) -> None:
    main = await rig.add_model(memory_mb=8000)
    fast = await rig.add_model(memory_mb=5000)
    await rig.assign("chat_main", main)
    await rig.assign("chat_fast", fast)

    await rig.manager.reconcile()

    # 양보 모드의 예산(9216MB)에 둘 다는 들지 않아 앞 자리만 올립니다.
    assert rig.launcher.alive() == ["llama-chat_main"]

    # 검증이 끝나지 않았거나 파일이 없는 모델은 올리지 않습니다.
    verifying = await rig.add_model(status=ModelStatus.VERIFYING)
    without_file = await rig.add_model(with_file=False)
    await rig.assign("chat_main", verifying)
    await rig.assign("chat_fast", without_file)
    await rig.manager.reconcile()

    assert rig.launcher.alive() == []


async def test_an_adapter_is_loaded_on_top_of_its_base_model(rig: _Rig) -> None:
    base_id = await rig.add_model(profile_id="gemma-4")
    adapter_id = await rig.add_adapter(base_id)
    await rig.assign("chat_main", adapter_id)

    await rig.manager.reconcile()

    command = rig.launcher.specs_of("llama-chat_main")[0].command
    # 바탕 모델의 파일을 올리고, 어댑터 파일을 그 위에 얹습니다.
    assert Path(_argument(command, "--model")).parts[-3:] == ("models", base_id, "model.gguf")
    assert Path(_argument(command, "--lora")).parts[-3:] == ("models", adapter_id, "model.gguf")
    # 별칭은 자리에 꽂힌 어댑터의 번호라서, 백엔드가 올라온 모델을 그대로 확인합니다.
    assert _argument(command, "--alias") == adapter_id
    # 따로 덧붙이는 인자는 맨 뒤에 그대로 남습니다.
    assert command[-3:] == ("--n-gpu-layers", "999", "--jinja")


async def test_a_plain_model_gets_no_adapter_argument(rig: _Rig) -> None:
    model_id = await rig.add_model()
    await rig.assign("chat_main", model_id)

    await rig.manager.reconcile()

    assert "--lora" not in rig.launcher.specs_of("llama-chat_main")[0].command


async def test_an_adapter_whose_base_cannot_be_used_is_not_loaded(rig: _Rig) -> None:
    base_id = await rig.add_model()
    adapter_id = await rig.add_adapter(base_id)
    await rig.set_status(base_id, ModelStatus.ARCHIVED)
    await rig.assign("chat_main", adapter_id)

    await rig.manager.reconcile()

    assert rig.launcher.alive() == []


async def test_a_vision_projector_is_loaded_with_the_main_chat_model(rig: _Rig) -> None:
    model_id = await rig.add_model(family="Gemma-4-E2B-It")
    projector_id = await rig.add_model(
        kind=ModelKind.VISION, memory_mb=1600, family="Gemma-4-E2B-It"
    )
    await rig.assign("chat_main", model_id)
    await rig.assign("vision", projector_id)

    await rig.manager.reconcile()

    # 화면 읽기 자리는 서버를 따로 띄우지 않고, 주 대화 서버가 프로젝터를 함께 올려 그림을 받습니다.
    assert [spec.name for spec, _process in rig.launcher.started] == ["llama-chat_main"]
    command = rig.launcher.specs_of("llama-chat_main")[0].command
    assert Path(_argument(command, "--mmproj")).parts[-3:] == ("models", projector_id, "model.gguf")
    assert command[-3:] == ("--n-gpu-layers", "999", "--jinja")


async def test_a_projector_made_for_another_model_is_not_loaded(rig: _Rig) -> None:
    model_id = await rig.add_model(family="Gemma-4-E2B-It")
    projector_id = await rig.add_model(kind=ModelKind.VISION, memory_mb=1600, family="Qwen3-VL")
    await rig.assign("chat_main", model_id)
    await rig.assign("vision", projector_id)

    await rig.manager.reconcile()

    assert "--mmproj" not in rig.launcher.specs_of("llama-chat_main")[0].command


async def test_a_server_that_dies_with_its_projector_comes_back_without_it(rig: _Rig) -> None:
    model_id = await rig.add_model()
    projector_id = await rig.add_model(kind=ModelKind.VISION, memory_mb=1600)
    await rig.assign("chat_main", model_id)
    await rig.assign("vision", projector_id)
    await rig.manager.reconcile()
    rig.launcher.processes_of("llama-chat_main")[0].exit(1)

    await rig.manager.reconcile()
    await rig.manager.reconcile()

    # 프로젝터를 빼고 곧바로 다시 띄웁니다. 대화는 되고 화면 읽기만 못 합니다.
    commands = [spec.command for spec in rig.launcher.specs_of("llama-chat_main")]
    assert len(commands) == 2
    assert "--mmproj" in commands[0]
    assert "--mmproj" not in commands[1]
    assert rig.manager.loaded_model_id("chat_main") == model_id


async def test_dead_server_is_restarted_after_a_delay(rig: _Rig) -> None:
    model_id = await rig.add_model()
    await rig.assign("chat_main", model_id)
    await rig.manager.reconcile()
    rig.launcher.processes_of("llama-chat_main")[0].exit(1)

    await rig.manager.reconcile()
    await rig.manager.reconcile()
    assert len(rig.launcher.started) == 1

    rig.clock.advance(5)
    await rig.manager.reconcile()
    assert len(rig.launcher.started) == 2
    assert rig.manager.loaded_model_id("chat_main") == model_id


async def test_a_server_that_keeps_dying_is_reported_to_the_user(rig: _Rig) -> None:
    model_id = await rig.add_model()
    await rig.assign("chat_main", model_id)

    # 띄울 때마다 곧 끝나는 서버: 다섯 번째로 끝났을 때 한 번 알립니다(PW-07).
    for attempt in range(5):
        await rig.manager.reconcile()
        rig.launcher.processes_of("llama-chat_main")[attempt].exit(1)
        await rig.manager.reconcile()
        if attempt < 4:
            assert rig.notices.notified == []
            rig.clock.advance(61)

    assert rig.notices.notified == [("llama-chat_main", 5)]


async def test_failed_slot_takes_a_different_model_right_away(rig: _Rig) -> None:
    broken = await rig.add_model()
    other = await rig.add_model()
    await rig.assign("chat_main", broken)
    await rig.manager.reconcile()
    rig.launcher.processes_of("llama-chat_main")[0].exit(1)
    await rig.manager.reconcile()

    # 사용자가 다른 모델로 바꾸면 기다리지 않고 띄웁니다.
    await rig.assign("chat_main", other)
    await rig.manager.reconcile()

    assert rig.manager.loaded_model_id("chat_main") == other


async def test_server_that_never_becomes_ready_is_stopped(rig: _Rig) -> None:
    model_id = await rig.add_model()
    await rig.assign("chat_main", model_id)
    rig.health.unhealthy.add("llama-chat_main")

    await rig.manager.reconcile()
    rig.clock.advance(29)
    await rig.manager.reconcile()
    assert rig.manager.states() == {"chat_main": ServerState.LOADING}

    rig.clock.advance(2)
    await rig.manager.reconcile()

    assert rig.manager.states() == {}
    assert rig.launcher.processes_of("llama-chat_main")[0].terminated is True


async def test_ready_server_that_stops_answering_is_replaced(rig: _Rig) -> None:
    model_id = await rig.add_model()
    await rig.assign("chat_main", model_id)
    await rig.manager.reconcile()
    await rig.manager.reconcile()

    rig.health.unhealthy.add("llama-chat_main")
    for _ in range(3):
        await rig.manager.reconcile()

    assert rig.manager.states() == {}
    assert rig.launcher.processes_of("llama-chat_main")[0].terminated is True


async def test_nothing_is_started_without_server_executable(
    db_engine: AsyncEngine, tmp_path: Path
) -> None:
    rig = _Rig(create_session_factory(db_engine), tmp_path, configured=False)
    await rig.assign("chat_main", await rig.add_model())

    await rig.manager.reconcile()

    assert rig.launcher.started == []
    with pytest.raises(EngineNotConfiguredError):
        async with rig.manager.trial(_trial_source()):
            pass
    await rig.assign("chat_main", None)


def _trial_source(**overrides: Any) -> ModelSource:
    values: dict[str, Any] = {
        "model_id": "trial-model",
        "storage_key": "models/trial-model/model.gguf",
        "context_size": 8192,
    }
    values.update(overrides)
    return ModelSource(**values)


async def test_trial_takes_the_gpu_measures_and_gives_it_back(rig: _Rig) -> None:
    model_id = await rig.add_model()
    await rig.assign("chat_main", model_id)
    await rig.manager.reconcile()
    rig.probe.readings = [GpuMemory(1000, 32768), GpuMemory(7500, 32768)]

    async with rig.manager.trial(_trial_source()) as trial:
        # 시험하는 동안 자리의 서버는 내려가 있고, 맞추기도 손대지 않습니다.
        await rig.manager.reconcile()
        assert rig.launcher.alive() == ["llama-trial"]
        assert trial.base_url == "http://127.0.0.1:8109"
        assert trial.gpu_memory_mb == 6500
        spec = rig.launcher.specs_of("llama-trial")[0]
        assert _argument(spec.command, "--alias") == "trial-model"
        assert _argument(spec.command, "--ctx-size") == "8192"

    assert rig.launcher.alive() == []
    await rig.manager.reconcile()
    assert rig.launcher.alive() == ["llama-chat_main"]


async def test_trial_without_gpu_reading_has_no_measurement(rig: _Rig) -> None:
    async with rig.manager.trial(_trial_source()) as trial:
        assert trial.gpu_memory_mb is None
        assert trial.load_seconds == 0


async def test_trial_fails_when_server_exits_or_never_answers(rig: _Rig) -> None:
    rig.launcher.fail_to_start.add("llama-trial")
    with pytest.raises(TrialLoadError) as cannot_start:
        async with rig.manager.trial(_trial_source()):
            pass
    rig.launcher.fail_to_start.clear()

    rig.health.unhealthy.add("llama-trial")
    original_start = rig.launcher.start

    async def start_and_tick(spec: Any) -> Any:
        process = await original_start(spec)
        # 띄운 뒤로 올리는 시간이 다 지나게 합니다.
        rig.clock.advance(31)
        return process

    rig.launcher.start = start_and_tick  # type: ignore[method-assign]
    with pytest.raises(TrialLoadError) as timed_out:
        async with rig.manager.trial(_trial_source()):
            pass

    assert cannot_start.value.code == "trial_load_failed"
    assert timed_out.value.code == "trial_load_timeout"
    # 실패해도 시험 서버는 남지 않고, 맞추기가 다시 돕니다.
    assert rig.launcher.alive() == []
    await rig.assign("chat_main", await rig.add_model())
    await rig.manager.reconcile()
    assert rig.launcher.alive() == ["llama-chat_main"]
