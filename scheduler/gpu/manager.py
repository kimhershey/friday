"""
@file manager.py
@description GPU 관리자(SCH-GPU-02) — 자리 배정에 맞게 대화·시각 추론 서버(EU-08)를 올리고 내립니다.
@module scheduler.gpu.manager

백엔드는 자리 테이블만 고치고, 실제로 모델을 올리고 내리는 일은 여기서 합니다(규칙 5).
정해진 간격으로 자리 테이블과 띄워 둔 서버를 견주어 맞춥니다. 모델을 가져올 때의 시험 적재도
여기서 GPU를 받아 가며, 그동안에는 자리의 서버를 내려 둡니다.
"""

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from harness.engines.profile_loader import load_profile_or_default
from scheduler.gpu.mode import ModeReader, read_operating_mode
from scheduler.gpu.plan import ModelSource, ServerPlan, plan_servers, without_projector
from scheduler.gpu.ports import GpuProbe
from scheduler.watch.ports import (
    HealthChecker,
    ManagedProcess,
    ProcessLauncher,
    UnitFailureNotifier,
)
from scheduler.watch.process_control import stop_process
from scheduler.watch.registry import ExecutionUnitSpec
from scheduler.watch.restart_policy import RestartPolicy, RestartTracker
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import EngineLinkSettings, GpuSettings, InferenceServerSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.models import ModelRow
from shared.domain.gpu_budget import BudgetModel, calculate_budget
from shared.domain.models import ModelKind, ModelStatus, get_slot_definition
from shared.domain.operating_mode import OperatingMode
from shared.ports.data_storage import LocalPathStorage
from shared.storage.keys import InvalidStorageKeyError, StorageKey

logger = logging.getLogger(__name__)

_UNIT_ID = "EU-08"
# 자리마다 띄우는 추론 서버의 실행 단위 이름의 앞머리.
_UNIT_NAME_PREFIX = "llama-"
_TRIAL_SLOT = "trial"
_UNHEALTHY_THRESHOLD = 3


def _gguf_family(model: ModelRow) -> str | None:
    """GGUF 파일에 적힌 모델의 이름(basename, 없으면 name)을 견주기 좋게 줄입니다. 모르면 None."""
    capabilities = model.capabilities if isinstance(model.capabilities, dict) else {}
    gguf = capabilities.get("gguf")
    if not isinstance(gguf, dict):
        return None
    name = gguf.get("basename") or gguf.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return name.strip().casefold()


def _projectors_of(
    usable: Mapping[str, tuple[ModelRow, str | None]],
    sources: Mapping[str, ModelSource],
    bases: Mapping[uuid.UUID, ModelRow],
) -> tuple[dict[str, ModelSource], tuple[str, ...]]:
    """
    비전 프로젝터(mmproj)가 꽂힌 자리와 그 파일을 고릅니다. 함께 쓰는 자리의 모델과 맞는 것만 고릅니다.

    프로젝터는 만든 바탕 모델에만 맞습니다. 맞지 않는 프로젝터를 얹으면 서버가 뜨지 않으므로, 두 파일에
    적힌 모델의 이름이 다르면 얹지 않습니다. 이름을 모르면 얹어 보고, 뜨지 않으면 빼고 띄웁니다.

    @returns 얹을 프로젝터(자리 이름마다), 맞지 않아 얹지 않는 것의 설명
    """
    projectors: dict[str, ModelSource] = {}
    mismatched: list[str] = []
    for slot, (model, _profile_id) in usable.items():
        source = sources.get(slot)
        if model.kind != ModelKind.VISION.value or source is None:
            continue
        host_slot = get_slot_definition(slot).shares_with
        host = usable.get(host_slot) if host_slot is not None else None
        if host is None:
            continue
        host_model = host[0]
        if host_model.base_model_id is not None:
            host_model = bases.get(host_model.base_model_id, host_model)
        family, host_family = _gguf_family(model), _gguf_family(host_model)
        if family is not None and host_family is not None and family != host_family:
            mismatched.append(f"{model.name} → {host_slot}({host_model.name})")
            continue
        projectors[slot] = source
    return projectors, tuple(mismatched)


def _unit_name(slot: str) -> str:
    """자리에 띄우는 추론 서버의 실행 단위 이름을 만듭니다."""
    return f"{_UNIT_NAME_PREFIX}{slot}"


class ServerState(StrEnum):
    """추론 서버 하나의 상태."""

    LOADING = "loading"  # 띄웠고 모델을 올리는 중
    READY = "ready"  # 요청을 받을 수 있음


class EngineNotConfiguredError(Exception):
    """추론 서버의 실행 파일이 설정되지 않았을 때의 오류."""


class TrialLoadError(Exception):
    """
    시험 적재에 실패했을 때의 오류.

    @param code: 실패한 이유의 부호(trial_load_failed, trial_load_timeout)
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class TrialServer:
    """
    시험 삼아 올린 추론 서버.

    @param base_url: 서버의 주소
    @param load_seconds: 띄운 뒤 요청을 받을 수 있게 되기까지 걸린 시간
    @param gpu_memory_mb: 올리면서 늘어난 GPU 메모리. 잴 수 없었으면 None
    """

    base_url: str
    load_seconds: float
    gpu_memory_mb: int | None


@dataclass
class _RunningServer:
    """띄워 둔 서버 하나의 실행 상태."""

    plan: ServerPlan
    spec: ExecutionUnitSpec
    process: ManagedProcess
    started_at: float
    state: ServerState = ServerState.LOADING
    unhealthy_count: int = 0


@dataclass
class _SlotHistory:
    """자리 하나의 실패 기록과 다음에 다시 띄울 수 있는 때."""

    tracker: RestartTracker
    retry_at: float = 0.0
    failed_plan: ServerPlan | None = field(default=None)


class InferenceServerManager:
    """
    대화·시각 추론 서버의 관리자.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: 저장 키를 디스크 위치로 푸는 저장소
    @param launcher: 프로세스를 띄우는 구현
    @param health_checker: 서버가 응답하는지 확인하는 구현
    @param probe: GPU 메모리를 재는 구현
    @param server: 추론 서버를 띄우는 방법
    @param link: 추론 서버의 주소와 포트(IF-06)
    @param gpu: GPU 메모리 예산
    @param speech_reserved_mb: 음성 서버의 몫으로 예산에서 떼어 두는 메모리(MB)
    @param policy: 다시 띄우는 간격의 정책
    @param stop_timeout_seconds: 내릴 때 기다리는 시간
    @param poll_seconds: 시험 적재에서 응답을 기다리며 확인하는 간격
    @param clock: 단조 증가 시계
    @param mode_reader: 지금의 운영 모드를 읽는 함수. 비우면 settings 테이블에서 읽습니다.
    @param notifier: 같은 서버가 거듭 멈추면 사용자에게 알리는 쪽(PW-07). 비우면 로그에만 남깁니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: LocalPathStorage,
        launcher: ProcessLauncher,
        health_checker: HealthChecker,
        probe: GpuProbe,
        server: InferenceServerSettings,
        link: EngineLinkSettings,
        gpu: GpuSettings,
        speech_reserved_mb: int = 0,
        policy: RestartPolicy,
        stop_timeout_seconds: float,
        poll_seconds: float = 0.5,
        clock: Callable[[], float] = time.monotonic,
        mode_reader: ModeReader | None = None,
        notifier: UnitFailureNotifier | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._launcher = launcher
        self._health_checker = health_checker
        self._probe = probe
        self._server = server
        self._link = link
        self._gpu = gpu
        self._speech_reserved_mb = speech_reserved_mb
        self._policy = policy
        self._stop_timeout_seconds = stop_timeout_seconds
        self._poll_seconds = poll_seconds
        self._clock = clock
        self._mode_reader = mode_reader if mode_reader is not None else self._read_mode
        self._notifier = notifier
        self._running: dict[str, _RunningServer] = {}
        self._history: dict[str, _SlotHistory] = {}
        self._trial_lock = asyncio.Lock()
        self._reconcile_lock = asyncio.Lock()
        self._suspended = False
        self._warned_not_configured = False
        # 비전 프로젝터를 얹지 않고 띄운다고 이미 알린 자리.
        self._warned_projector: set[str] = set()
        self._warned_mismatched: tuple[str, ...] = ()
        self._warned_over_budget: tuple[str, ...] = ()

    # ── 바깥에서 쓰는 것 ──────────────────────────────────────

    @property
    def is_configured(self) -> bool:
        """추론 서버의 실행 파일이 설정돼 있는지."""
        return self._server.llama_server_path is not None

    def states(self) -> dict[str, ServerState]:
        """띄워 둔 서버의 자리 이름과 상태."""
        return {slot: server.state for slot, server in self._running.items()}

    def loaded_model_id(self, slot: str) -> str | None:
        """자리의 서버에 올라와 있는 모델의 번호. 서버가 없으면 None."""
        server = self._running.get(slot)
        return server.plan.source.model_id if server is not None else None

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 자리 배정과 서버를 맞춥니다. 끝날 때 모두 내립니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        try:
            while not stop_event.is_set():
                try:
                    await self.reconcile()
                except Exception:
                    logger.exception("추론 서버를 맞추다 오류가 났습니다")
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(self._server.reconcile_seconds):
                        await stop_event.wait()
        finally:
            await self.stop_all()

    async def reconcile(self) -> None:
        """자리 테이블을 읽어 띄워 둔 서버를 한 번 맞춥니다."""
        if not self.is_configured:
            self._warn_not_configured()
            return

        # 한 번에 한 흐름만 서버를 건드립니다. 시험 적재가 GPU를 쓰는 동안에는 손대지 않습니다.
        async with self._reconcile_lock:
            if self._suspended:
                return
            await self._reconcile_locked()

    async def _reconcile_locked(self) -> None:
        """자리 테이블과 띄워 둔 서버를 견주어 맞춥니다. 잠금을 쥔 채로 부릅니다."""
        desired = {plan.slot: self._fallback_plan(plan) for plan in await self._read_plans()}

        # 1) 필요 없어졌거나 모델이 바뀐 서버를 먼저 내려 메모리를 비웁니다.
        for slot in list(self._running):
            if desired.get(slot) != self._running[slot].plan:
                await self._stop(slot)

        # 2) 띄워 둔 서버가 살아 있고 응답하는지 봅니다.
        for slot in list(self._running):
            await self._check(slot)

        # 3) 없는 서버를 띄웁니다. 방금 실패한 자리는 정해진 시간 뒤에 다시 띄웁니다.
        for slot, plan in desired.items():
            if slot not in self._running:
                await self._start_if_due(plan)

    async def stop_all(self) -> None:
        """띄워 둔 서버를 모두 내립니다."""
        for slot in list(self._running):
            await self._stop(slot)

    @contextlib.asynccontextmanager
    async def trial(self, source: ModelSource) -> AsyncIterator[TrialServer]:
        """
        모델을 시험 삼아 올립니다. 쓰는 동안 자리의 서버는 내려 두고, 끝나면 다시 맞춥니다.

        @param source: 올릴 모델
        @returns 시험 서버의 주소와 실측값
        @raises EngineNotConfiguredError 추론 서버의 실행 파일이 설정되지 않았을 때
        @raises TrialLoadError 올리지 못했을 때
        """
        if not self.is_configured:
            raise EngineNotConfiguredError

        async with self._trial_lock:
            self._suspended = True
            process: ManagedProcess | None = None
            try:
                # 맞추던 흐름이 끝나기를 기다렸다가 GPU를 비우고, 올리기 전의 메모리를 재 둡니다.
                async with self._reconcile_lock:
                    await self.stop_all()
                before = await self._probe.read()

                plan = ServerPlan(slot=_TRIAL_SLOT, source=source, port=self._link.trial_port)
                spec = self._build_spec(plan)
                started_at = self._clock()
                try:
                    process = await self._launcher.start(spec)
                except OSError as error:
                    raise TrialLoadError("trial_load_failed") from error
                await self._wait_until_ready(spec, process, started_at)
                load_seconds = self._clock() - started_at

                after = await self._probe.read()
                gpu_memory_mb: int | None = None
                if before is not None and after is not None and after.used_mb > before.used_mb:
                    gpu_memory_mb = after.used_mb - before.used_mb

                yield TrialServer(
                    base_url=self._base_url(plan.port),
                    load_seconds=load_seconds,
                    gpu_memory_mb=gpu_memory_mb,
                )
            finally:
                if process is not None:
                    await stop_process(process, timeout_seconds=self._stop_timeout_seconds)
                self._suspended = False

    # ── 읽기 ─────────────────────────────────────────────

    async def _read_mode(self) -> OperatingMode:
        """settings 테이블에서 지금의 운영 모드를 읽습니다."""
        return await read_operating_mode(self._session_factory)

    async def _read_plans(self) -> tuple[ServerPlan, ...]:
        """지금 운영 모드의 자리 배정에서 띄워 둘 서버를 정합니다."""
        mode = await self._mode_reader()
        async with session_scope(self._session_factory) as session:
            assignments = await ModelsRepository(session).list_slots(mode)
            usable = {
                assignment.slot_name: (assignment.model, assignment.profile_id)
                for assignment in assignments
                if assignment.model is not None
                and assignment.model.status == ModelStatus.AVAILABLE.value
            }
            budget_models = {
                slot: BudgetModel(
                    model_id=str(model.id),
                    size_bytes=model.size_bytes,
                    measurements=dict(model.measurements),
                )
                for slot, (model, _profile_id) in usable.items()
            }
            # 어댑터는 바탕 모델의 파일과 함께 올리므로 바탕 모델도 읽어 둡니다.
            base_ids = {
                model.base_model_id
                for model, _profile_id in usable.values()
                if model.base_model_id is not None
            }
            bases = await ModelsRepository(session).get_many(base_ids)
            sources = {
                slot: source
                for slot, (model, profile_id) in usable.items()
                if (source := self._source_of(model, profile_id, bases)) is not None
            }
            projectors, mismatched = _projectors_of(usable, sources, bases)
        if mismatched != self._warned_mismatched:
            self._warned_mismatched = mismatched
            if mismatched:
                logger.warning(
                    "비전 프로젝터가 함께 쓰는 자리의 모델과 맞지 않아 얹지 않습니다: %s",
                    ", ".join(mismatched),
                )

        report = calculate_budget(
            budget_models,
            total_mb=self._gpu.total_memory_mb,
            budget_mb=self._gpu.budget_for(mode, reserved_mb=self._speech_reserved_mb),
        )
        result = plan_servers(report, sources, self._link.slot_ports, projectors)
        if result.over_budget_slots != self._warned_over_budget:
            self._warned_over_budget = result.over_budget_slots
            if result.over_budget_slots:
                logger.warning(
                    "GPU 메모리 예산에 들지 않아 올리지 않는 자리: %s",
                    ", ".join(result.over_budget_slots),
                )
        return result.plans

    @staticmethod
    def _source_of(
        model: ModelRow, profile_id: str | None, bases: Mapping[uuid.UUID, ModelRow]
    ) -> ModelSource | None:
        """
        등록부의 모델에서 올리는 데 필요한 값을 꺼냅니다. 올릴 수 없는 모델은 None입니다.

        @param model: 자리에 꽂힌 모델
        @param profile_id: 그 모델의 프로필
        @param bases: 어댑터들의 바탕 모델(모델 번호로 찾음)
        """
        if model.storage_key is None:
            return None
        context_size = load_profile_or_default(profile_id).context.operating
        if model.kind != ModelKind.ADAPTER.value:
            return ModelSource(
                model_id=str(model.id), storage_key=model.storage_key, context_size=context_size
            )

        # 어댑터: 바탕 모델의 파일을 올리고 어댑터를 그 위에 얹습니다. 별칭은 어댑터의 번호입니다.
        base = bases.get(model.base_model_id) if model.base_model_id is not None else None
        if base is None or base.storage_key is None:
            return None
        if base.status != ModelStatus.AVAILABLE.value:
            return None
        return ModelSource(
            model_id=str(model.id),
            storage_key=base.storage_key,
            context_size=context_size,
            adapter_storage_key=model.storage_key,
        )

    # ── 띄우고 내리기 ─────────────────────────────────────────

    def _base_url(self, port: int) -> str:
        return f"http://{self._link.host}:{port}"

    def _build_spec(self, plan: ServerPlan) -> ExecutionUnitSpec:
        """
        추론 서버 하나의 실행 방법을 만듭니다. 셸을 거치지 않습니다.

        @raises EngineNotConfiguredError 실행 파일이 설정되지 않았을 때
        @raises InvalidStorageKeyError 저장 키가 규칙에 맞지 않을 때
        """
        executable = self._server.llama_server_path
        if executable is None:
            raise EngineNotConfiguredError
        # 파일의 위치는 띄울 때마다 저장 키에서 풉니다. 어디에도 적어 두지 않습니다.
        model_path = self._storage.local_path(StorageKey.parse(plan.source.storage_key))
        command = (
            str(executable),
            "--model",
            str(model_path),
            "--host",
            self._link.host,
            "--port",
            str(plan.port),
            "--alias",
            plan.source.model_id,
            "--ctx-size",
            str(plan.source.context_size),
            *self._adapter_args(plan.source),
            *self._projector_args(plan.source),
            *self._server.llama_server_args,
        )
        return ExecutionUnitSpec(
            unit_id=_UNIT_ID,
            name=_unit_name(plan.slot),
            command=command,
            working_dir=PROJECT_ROOT,
            start_order=0,
            health_url=f"{self._base_url(plan.port)}/health",
        )

    def _adapter_args(self, source: ModelSource) -> tuple[str, ...]:
        """바탕 모델과 함께 올릴 어댑터가 있으면 그 파일을 가리키는 인자를 만듭니다."""
        if source.adapter_storage_key is None:
            return ()
        adapter_path = self._storage.local_path(StorageKey.parse(source.adapter_storage_key))
        return ("--lora", str(adapter_path))

    def _projector_args(self, source: ModelSource) -> tuple[str, ...]:
        """그림을 받게 할 비전 프로젝터가 있으면 그 파일을 가리키는 인자를 만듭니다."""
        if source.projector_storage_key is None:
            return ()
        projector_path = self._storage.local_path(StorageKey.parse(source.projector_storage_key))
        return ("--mmproj", str(projector_path))

    def _fallback_plan(self, plan: ServerPlan) -> ServerPlan:
        """
        비전 프로젝터를 얹고 띄우다 실패한 서버는 프로젝터를 빼고 띄웁니다. 대화는 되고 화면 읽기만 못 합니다.

        자리 배정이 바뀌어 계획이 달라지거나, 뺀 서버마저 실패하면 다시 얹어 봅니다.
        """
        if plan.source.projector_storage_key is None:
            return plan
        history = self._history.get(plan.slot)
        if history is None or history.failed_plan != plan:
            return plan
        if plan.slot not in self._warned_projector:
            self._warned_projector.add(plan.slot)
            logger.warning(
                "화면 읽기 모델(비전 프로젝터)을 얹고 %s 자리의 서버를 띄우지 못해 빼고 띄웁니다. "
                "화면 보기와 화면 조작은 쓸 수 없습니다.",
                plan.slot,
            )
        return without_projector(plan)

    async def _start_if_due(self, plan: ServerPlan) -> None:
        """자리의 서버를 띄웁니다. 방금 실패한 같은 모델은 정해진 시간이 지난 뒤에만 띄웁니다."""
        history = self._history.setdefault(plan.slot, _SlotHistory(RestartTracker(self._policy)))
        is_same_as_failed = history.failed_plan == plan
        if is_same_as_failed and self._clock() < history.retry_at:
            return

        try:
            spec = self._build_spec(plan)
            process = await self._launcher.start(spec)
        except (OSError, InvalidStorageKeyError):
            await self._record_failure(plan, "띄우지 못함")
            return

        self._running[plan.slot] = _RunningServer(
            plan=plan, spec=spec, process=process, started_at=self._clock()
        )
        logger.info(
            "추론 서버 시작: %s 자리, 모델 %s, pid=%d", plan.slot, plan.source.model_id, process.pid
        )

    async def _check(self, slot: str) -> None:
        """띄워 둔 서버 하나가 살아 있고 응답하는지 봅니다."""
        server = self._running[slot]

        # 프로세스가 끝났으면 실패로 적고 다음에 다시 띄웁니다.
        if server.process.returncode is not None:
            del self._running[slot]
            await self._record_failure(
                server.plan, f"프로세스 종료(코드 {server.process.returncode})"
            )
            return

        if await self._health_checker.is_healthy(server.spec):
            if server.state is not ServerState.READY:
                logger.info("추론 서버 준비됨: %s 자리", slot)
            server.state = ServerState.READY
            server.unhealthy_count = 0
            return

        # 모델을 올리는 동안에는 정해진 시간까지 기다려 줍니다.
        if server.state is ServerState.LOADING:
            if self._clock() - server.started_at < self._server.load_timeout_seconds:
                return
            await self._stop(slot)
            await self._record_failure(server.plan, "모델을 올리다 시간이 다 됨")
            return

        server.unhealthy_count += 1
        if server.unhealthy_count >= _UNHEALTHY_THRESHOLD:
            await self._stop(slot)
            await self._record_failure(server.plan, "상태 점검에 응답 없음")

    async def _stop(self, slot: str) -> None:
        """자리의 서버를 내립니다."""
        server = self._running.pop(slot, None)
        if server is None:
            return
        await stop_process(server.process, timeout_seconds=self._stop_timeout_seconds)
        logger.info("추론 서버 내림: %s 자리", slot)

    async def _record_failure(self, plan: ServerPlan, reason: str) -> None:
        """실패를 적고 다음에 다시 띄울 수 있는 때를 정합니다. 거듭 실패했으면 사용자에게 알립니다(PW-07)."""
        history = self._history.setdefault(plan.slot, _SlotHistory(RestartTracker(self._policy)))
        decision = history.tracker.record_failure(self._clock())
        history.retry_at = self._clock() + decision.delay_seconds
        history.failed_plan = plan
        log = logger.error if decision.gave_up else logger.warning
        log(
            "추론 서버 멈춤: %s 자리, %s. %.0f초 뒤 다시 띄웁니다.",
            plan.slot,
            reason,
            decision.delay_seconds,
        )
        if decision.gave_up and self._notifier is not None:
            await self._notifier.notify_unit(_unit_name(plan.slot), decision.failure_count)

    async def _wait_until_ready(
        self, spec: ExecutionUnitSpec, process: ManagedProcess, started_at: float
    ) -> None:
        """
        시험 서버가 요청을 받을 수 있을 때까지 기다립니다.

        @raises TrialLoadError 프로세스가 끝났거나 정해진 시간이 다 됐을 때
        """
        while True:
            if process.returncode is not None:
                raise TrialLoadError("trial_load_failed")
            if await self._health_checker.is_healthy(spec):
                return
            if self._clock() - started_at >= self._server.load_timeout_seconds:
                raise TrialLoadError("trial_load_timeout")
            await asyncio.sleep(self._poll_seconds)

    def _warn_not_configured(self) -> None:
        """실행 파일이 설정되지 않았다는 것을 한 번만 알립니다."""
        if self._warned_not_configured:
            return
        self._warned_not_configured = True
        logger.warning(
            "추론 서버의 실행 파일이 설정되지 않아 모델을 올리지 않습니다 "
            "(FRIDAY_ENGINE_LLAMA_SERVER_PATH)"
        )
