"""
@file test_model_import_end_to_end.py
@description 모델 두 개를 올려 가져오고 자리에서 바꿔 가며 대화하는 흐름을, 실제 프로세스와 PostgreSQL로 끝에서 끝까지 확인합니다.
@module tests.integration.test_model_import_end_to_end

백엔드의 모델 관리 API(IF-02, IF-10) → 작업 테이블(IF-04) → 작업 실행기의 가져오기 처리기와 GPU 관리자 →
추론 서버(IF-06)까지 실제 코드로 잇습니다. 추론 서버만 같은 인자를 받는 가짜 프로그램으로 바꿉니다.
자리 배정은 다른 테스트와 겹치지 않게 양보 모드를 씁니다.
"""

import asyncio
import contextlib
import socket
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from harness.engines.llama_cpp import LlamaCppEngine
from harness.engines.openai_compatible import create_engine_client
from harness.engines.ports import ChatRequest, TextDelta
from harness.engines.profile_loader import load_profile
from harness.messages import user_message
from scheduler.gpu.adapters import NullGpuProbe
from scheduler.gpu.manager import InferenceServerManager, ServerState
from scheduler.jobs.model_import.download import HttpModelDownloader
from scheduler.jobs.model_import.handler import ModelImportHandler
from scheduler.jobs.model_import.trial import EngineChatTrial
from scheduler.jobs.runner import JobRunner
from scheduler.tests.fakes import build_gguf
from scheduler.watch.adapters import AsyncioProcessLauncher, HttpHealthChecker
from scheduler.watch.restart_policy import RestartPolicy
from shared.config.settings import EngineLinkSettings, InferenceServerSettings, JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.models import SLOT_DEFINITIONS
from shared.domain.operating_mode import OperatingMode
from shared.protocol.service_token import build_authorization_value
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(sys.platform == "win32", reason="가짜 서버를 셸 스크립트로 띄웁니다"),
]

_MODE = OperatingMode.YIELD
_LOOPBACK = "127.0.0.1"
_FAKE_SERVER = Path(__file__).with_name("fake_llama_server.py")
# 가짜 서버가 올리다 실패하게 만드는 표식. fake_llama_server.py의 값과 같아야 합니다.
_UNLOADABLE_MARK = b"FAKE-UNLOADABLE"
# 가짜 서버가 어댑터를 얹어 떴을 때 답에 덧붙이는 말. fake_llama_server.py의 값과 같아야 합니다.
_ADAPTER_NOTE = "어댑터를 얹었습니다."
_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}


def _free_port() -> int:
    """지금 비어 있는 포트 하나를 고릅니다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((_LOOPBACK, 0))
        port: int = probe.getsockname()[1]
    return port


def _write_launcher(directory: Path) -> Path:
    """가짜 서버를 llama-server처럼 실행 파일 하나로 띄울 수 있게 감쌉니다."""
    launcher = directory / "llama-server"
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{_FAKE_SERVER}" "$@"\n')
    launcher.chmod(0o755)
    return launcher


def _gguf(name: str, *, tail: bytes = b"") -> bytes:
    metadata = {
        "general.architecture": "llama",
        "general.name": name,
        "general.license": "apache-2.0",
        "general.file_type": 15,
        "llama.context_length": 8192,
    }
    return build_gguf(metadata, tail=b"\x00" * 512 + tail)


class _Stack:
    """백엔드 앱, 작업 큐, GPU 관리자를 같은 DB와 저장소에 묶은 시험대."""

    def __init__(self, db_engine: AsyncEngine, root: Path) -> None:
        self.session_factory: SessionFactory = create_session_factory(db_engine)
        self.storage = LocalFileStorage(root / "storage")
        self.link = EngineLinkSettings(
            chat_main_port=_free_port(),
            chat_fast_port=_free_port(),
            trial_port=_free_port(),
            _env_file=None,
        )
        backend_settings = build_test_settings()
        self.backend = httpx.AsyncClient(
            transport=httpx.ASGITransport(
                app=create_app(backend_settings, engine=db_engine, storage=self.storage)
            ),
            base_url="http://backend.test",
        )
        self.health_checker = HttpHealthChecker(timeout_seconds=2)
        self.manager = InferenceServerManager(
            session_factory=self.session_factory,
            storage=self.storage,
            launcher=AsyncioProcessLauncher(),
            health_checker=self.health_checker,
            probe=NullGpuProbe(),
            server=InferenceServerSettings(
                llama_server_path=_write_launcher(root),
                llama_server_args=[],
                load_timeout_seconds=20,
                _env_file=None,
            ),
            link=self.link,
            gpu=backend_settings.gpu,
            policy=RestartPolicy(
                min_delay_seconds=1, max_delay_seconds=5, max_failures=3, failure_window_seconds=60
            ),
            stop_timeout_seconds=5,
            poll_seconds=0.05,
            mode_reader=self._mode,
        )
        handler = ModelImportHandler(
            session_factory=self.session_factory,
            storage=self.storage,
            downloader=HttpModelDownloader(self.storage, timeout_seconds=5, retries=0),
            launcher=self.manager,
            chat_trial=EngineChatTrial(self.link),
        )
        self.runner = JobRunner(
            session_factory=self.session_factory,
            handlers=[handler],
            settings=JobQueueSettings(poll_seconds=0.05, heartbeat_seconds=1, _env_file=None),
        )

    async def _mode(self) -> OperatingMode:
        return _MODE

    async def clear(self) -> None:
        """다른 테스트가 남긴 작업과 양보 모드의 자리 배정을 비웁니다."""
        async with session_scope(self.session_factory) as session:
            await session.execute(delete(JobRow))
            models = ModelsRepository(session)
            for definition in SLOT_DEFINITIONS:
                await models.assign_slot(_MODE, definition.name, None, budget={})

    async def aclose(self) -> None:
        await self.manager.stop_all()
        await self.clear()
        await self.health_checker.aclose()
        await self.backend.aclose()

    async def upload(self, name: str, content: bytes, **extra: Any) -> str:
        """
        화면이 하듯 올리기 표를 받고(IF-02), 그 표로 파일을 올립니다(IF-10).

        @param extra: 요청에 더하거나 바꿀 값(종류, 바탕 모델 등)
        """
        body = {
            "name": name,
            "version": "q4",
            "kind": "chat",
            "model_format": "gguf",
            "file_name": f"{name}.gguf",
            "size_bytes": len(content),
            **extra,
        }
        opened = await self.backend.post("/models/uploads", json=body, headers=_HEADERS)
        assert opened.status_code == 201, opened.text
        ticket = opened.json()
        stored = await self.backend.put(
            ticket["upload_path"],
            content=content,
            headers={"Authorization": f"Bearer {ticket['token']}"},
        )
        assert stored.status_code == 201, stored.text
        model_id: str = ticket["model"]["id"]
        return model_id

    async def model(self, model_id: str) -> dict[str, Any]:
        response = await self.backend.get(f"/models/{model_id}", headers=_HEADERS)
        assert response.status_code == 200
        view: dict[str, Any] = response.json()
        return view

    async def assign_main(self, model_id: str) -> None:
        """주 대화 자리에 모델을 꽂습니다. 예산 확인은 백엔드가 합니다."""
        response = await self.backend.put(
            f"/models/slots/{_MODE.value}",
            json={"assignments": {"chat_main": model_id}},
            headers=_HEADERS,
        )
        assert response.status_code == 200, response.text

    async def wait_main_ready(self, model_id: str) -> None:
        """GPU 관리자가 주 대화 자리에 그 모델을 올려 응답할 때까지 맞춥니다."""
        async with asyncio.timeout(20):
            while True:
                await self.manager.reconcile()
                is_loaded = self.manager.loaded_model_id("chat_main") == model_id
                if is_loaded and self.manager.states().get("chat_main") is ServerState.READY:
                    return
                await asyncio.sleep(0.05)

    async def ask_main(self, model_id: str, profile_id: str) -> str:
        """대화 서비스와 같은 어댑터로 주 대화 자리의 서버에 묻습니다."""
        client = create_engine_client(
            self.link.base_url("chat_main"), connect_timeout_seconds=2, read_timeout_seconds=10
        )
        try:
            engine = LlamaCppEngine(client=client, profile=load_profile(profile_id), model=model_id)
            request = ChatRequest(messages=[user_message("안녕하세요")])
            parts: list[str] = []
            async with contextlib.aclosing(engine.stream_chat(request)) as events:
                async for event in events:
                    if isinstance(event, TextDelta):
                        parts.append(event.text)
            return "".join(parts)
        finally:
            await client.aclose()


@pytest.fixture
async def stack(db_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[_Stack]:
    test_stack = _Stack(db_engine, tmp_path)
    await test_stack.clear()
    yield test_stack
    await test_stack.aclose()


async def test_two_models_are_imported_and_switched_in_the_main_slot(stack: _Stack) -> None:
    suffix = uuid.uuid4().hex[:6]
    first_id = await stack.upload(f"gemma-4-e2e-{suffix}", _gguf("Gemma 4 E2E"))
    second_id = await stack.upload(f"custom-e2e-{suffix}", _gguf("Custom E2E"))

    # 1) 작업 실행기가 가져오기 두 건을 차례로 처리합니다. 시험 적재는 실제 프로세스로 합니다.
    assert await stack.runner.run_once() is True
    assert await stack.runner.run_once() is True
    assert await stack.runner.run_once() is False

    first = await stack.model(first_id)
    second = await stack.model(second_id)
    assert (first["status"], second["status"]) == ("available", "available")
    assert first["profile_id"] == "gemma-4"
    assert second["profile_id"] == "default"
    assert first["quantization"] == "Q4_K_M"
    assert first["license"]["name"] == "apache-2.0"
    assert first["import_progress"] is None
    # 시험이 끝나면 시험 서버는 내려가 있습니다.
    assert stack.manager.states() == {}

    # 2) 첫 모델을 주 대화 자리에 꽂으면 그 모델로 서버가 뜨고 한국어로 답합니다.
    await stack.assign_main(first_id)
    await stack.wait_main_ready(first_id)
    assert f"모델 {first_id}입니다" in await stack.ask_main(first_id, "gemma-4")

    # 3) 둘째 모델로 바꾸면 서버가 내려갔다가 둘째 모델로 다시 뜹니다.
    await stack.assign_main(second_id)
    await stack.wait_main_ready(second_id)
    assert f"모델 {second_id}입니다" in await stack.ask_main(second_id, "default")


async def test_an_adapter_is_imported_and_served_on_top_of_its_base_model(stack: _Stack) -> None:
    suffix = uuid.uuid4().hex[:6]
    base_id = await stack.upload(f"gemma-4-base-{suffix}", _gguf("Gemma 4 Base"))
    assert await stack.runner.run_once() is True

    # 1) 바탕 모델을 골라 어댑터를 올리면, 바탕 모델과 함께 시험 삼아 올려 보고 등록합니다.
    adapter_file = build_gguf(
        {"general.type": "adapter", "general.architecture": "llama", "adapter.type": "lora"},
        tail=b"\x00" * 128,
    )
    adapter_id = await stack.upload(
        f"friday-lora-{suffix}",
        adapter_file,
        kind="adapter",
        base_model_id=base_id,
        external_training=True,
        dataset_version="v1",
    )
    assert await stack.runner.run_once() is True

    adapter = await stack.model(adapter_id)
    assert (adapter["status"], adapter["status_detail"]) == ("available", None)
    assert adapter["base_model_id"] == base_id
    # 입력 형태가 같으므로 바탕 모델의 프로필을 잇습니다.
    assert adapter["profile_id"] == "gemma-4"
    assert adapter["capabilities"]["korean_chat"] is True
    assert stack.manager.states() == {}

    # 2) 어댑터를 주 대화 자리에 꽂으면, 바탕 모델에 어댑터를 얹은 서버가 떠서 답합니다.
    await stack.assign_main(adapter_id)
    await stack.wait_main_ready(adapter_id)
    answer = await stack.ask_main(adapter_id, "gemma-4")
    assert f"모델 {adapter_id}입니다" in answer
    assert _ADAPTER_NOTE in answer

    # 3) 바탕 모델만 꽂으면 어댑터 없이 뜹니다.
    await stack.assign_main(base_id)
    await stack.wait_main_ready(base_id)
    assert _ADAPTER_NOTE not in await stack.ask_main(base_id, "gemma-4")


async def test_file_that_the_server_cannot_load_fails_the_import(stack: _Stack) -> None:
    # 머리는 맞는 GGUF라 확인 단계는 지나지만, 서버가 올리다 끝나는 파일입니다.
    content = _gguf("Broken", tail=_UNLOADABLE_MARK)
    model_id = await stack.upload(f"broken-e2e-{uuid.uuid4().hex[:6]}", content)

    assert await stack.runner.run_once() is True

    model = await stack.model(model_id)
    assert model["status"] == "failed"
    assert model["status_detail"] == "trial_load_failed"
    assert stack.manager.states() == {}
