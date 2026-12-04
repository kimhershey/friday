"""
@file test_assembly.py
@description 작업 실행기 본체의 조립과, 세 부분을 함께 돌리고 함께 내리는 흐름을 확인합니다.
@module scheduler.tests.test_assembly
"""

import asyncio
from pathlib import Path

from scheduler.assembly import build_scheduler_parts, run_parts
from scheduler.tests.fakes import build_scheduler_settings
from shared.config.settings import (
    InferenceServerSettings,
    SpeechServerSettings,
    StorageSettings,
    WatchSettings,
)
from shared.domain.jobs import JobKind


async def test_parts_are_built_from_settings_without_starting_anything(tmp_path: Path) -> None:
    settings = build_scheduler_settings(
        watch=WatchSettings(web_command=["node", "server.js"], _env_file=None),
        storage=StorageSettings(root=tmp_path, _env_file=None),
        inference_server=InferenceServerSettings(
            llama_server_path=Path("/opt/llama/llama-server"), _env_file=None
        ),
    )

    parts = build_scheduler_parts(settings)

    try:
        # 작업 큐는 모델 가져오기, 학습 데이터 묶음 만들기, 모델 평가, 자동 점수를 처리하고, GPU 관리자는 설정된 실행 파일을 씁니다.
        assert parts.job_runner.kinds == [
            JobKind.MODEL_IMPORT,
            JobKind.DATASET_EXPORT,
            JobKind.MODEL_EVAL,
            JobKind.AUTO_SCORE,
            JobKind.BACKUP,
        ]
        assert parts.gpu_manager.is_configured is True
        assert parts.gpu_manager.states() == {}
        assert parts.speech_servers.names == ()
        assert [status.name for status in parts.supervisor.snapshot()] == [
            "backend",
            "web",
            "agent",
        ]
    finally:
        await parts.aclose()


async def test_inference_server_is_optional(tmp_path: Path) -> None:
    settings = build_scheduler_settings(
        watch=WatchSettings(web_command=["node", "server.js"], _env_file=None),
        storage=StorageSettings(root=tmp_path, _env_file=None),
    )

    parts = build_scheduler_parts(settings)

    try:
        assert parts.gpu_manager.is_configured is False
    finally:
        await parts.aclose()


async def test_the_stt_server_is_handed_to_the_speech_server_manager(tmp_path: Path) -> None:
    settings = build_scheduler_settings(
        watch=WatchSettings(web_command=["node", "server.js"], _env_file=None),
        storage=StorageSettings(root=tmp_path, _env_file=None),
        speech_servers=SpeechServerSettings(stt_enabled=True, _env_file=None),
    )

    parts = build_scheduler_parts(settings)

    try:
        # 음성 인식 서버는 프로세스 감시가 아니라 음성 서버 관리자가 운영 모드에 맞춰 띄웁니다.
        assert parts.speech_servers.names == ("stt",)
        assert parts.speech_servers.states() == {}
        assert "stt" not in [status.name for status in parts.supervisor.snapshot()]
    finally:
        await parts.aclose()


async def test_parts_run_until_stop_signal() -> None:
    stop_event = asyncio.Event()
    stopped: list[str] = []

    async def part(event: asyncio.Event, name: str) -> None:
        await event.wait()
        stopped.append(name)

    task = asyncio.create_task(
        run_parts(
            [
                ("가", lambda event: part(event, "a")),
                ("나", lambda event: part(event, "b")),
            ],
            stop_event,
        )
    )
    await asyncio.sleep(0)
    assert not task.done()

    stop_event.set()
    await task

    assert sorted(stopped) == ["a", "b"]


async def test_crash_of_one_part_stops_the_others() -> None:
    stop_event = asyncio.Event()
    stopped: list[str] = []

    async def healthy(event: asyncio.Event) -> None:
        await event.wait()
        stopped.append("healthy")

    async def broken(_event: asyncio.Event) -> None:
        raise RuntimeError("고장")

    async with asyncio.timeout(2):
        await run_parts([("멀쩡한 부분", healthy), ("고장 난 부분", broken)], stop_event)

    assert stop_event.is_set()
    assert stopped == ["healthy"]
