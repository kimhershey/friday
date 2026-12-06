"""
@file cosyvoice_engine.py
@description 음성 합성 서버 — CosyVoice 2로 문장을 소리로 바꾸는 엔진입니다(`SynthesisEngine`의 구현).
@module engines.tts.cosyvoice_engine

CosyVoice는 자기 Python 환경에서만 돌기 때문에, 그 Python으로 작업자 프로세스
(`cosyvoice_worker.py`)를 띄우고 표준 입출력으로 문장과 소리를 주고받습니다.
작업자가 죽으면 다음 문장에서 다시 띄웁니다. 어느 GPU를 쓸지는 여기서 정하지 않습니다(규칙 5).
"""

import contextlib
import json
import logging
import subprocess
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Protocol

from engines.runtime import EngineLoadError, EngineRunError
from engines.tts.ports import Synthesis

logger = logging.getLogger(__name__)

WORKER_PATH = Path(__file__).with_name("cosyvoice_worker.py")
# 문장 하나의 소리로 받아들이는 가장 큰 크기(바이트). 넘으면 작업자가 잘못된 것으로 봅니다.
_MAX_AUDIO_BYTES = 64 * 1024 * 1024
# 작업자를 내릴 때 스스로 끝나기를 기다리는 시간(초).
_CLOSE_WAIT_SECONDS = 5.0


@dataclass(frozen=True)
class CosyVoiceOptions:
    """
    CosyVoice 2를 돌리는 방법.

    @param python: CosyVoice를 깐 Python의 실행 파일. 없으면 올리지 못합니다.
    @param repo_dir: 받아 둔 CosyVoice 저장소. 없으면 올리지 못합니다.
    @param model_dir: 받아 둔 모델(CosyVoice2-0.5B)의 폴더
    @param reference_audio: 목소리의 기준이 되는 짧은 녹음
    @param reference_text: 그 녹음에서 말한 글이 든 파일
    @param speed: 말하는 빠르기(1이 보통)
    @param fp16: 반정밀도로 돌릴지(GPU에서만 뜻이 있습니다)
    @param start_timeout_seconds: 작업자가 모델을 올릴 때까지 기다리는 시간
    @param request_timeout_seconds: 문장 하나를 기다리는 시간
    """

    python: Path | None
    repo_dir: Path | None
    model_dir: Path
    reference_audio: Path
    reference_text: Path
    speed: float = 1.0
    fp16: bool = False
    start_timeout_seconds: float = 600.0
    request_timeout_seconds: float = 30.0


class WorkerProcess(Protocol):
    """작업자 프로세스의 모양. `subprocess.Popen`이 따릅니다."""

    stdin: IO[bytes] | None
    stdout: IO[bytes] | None

    def poll(self) -> int | None:
        """끝났으면 종료 코드, 돌고 있으면 None."""
        ...

    def kill(self) -> None:
        """강제로 끝냅니다."""
        ...

    def wait(self, timeout: float | None = None) -> int:
        """끝날 때까지 기다립니다."""
        ...


Spawn = Callable[[Sequence[str], Path], WorkerProcess]


def _spawn_worker(command: Sequence[str], working_dir: Path) -> WorkerProcess:
    """작업자 프로세스를 띄웁니다. 셸을 거치지 않고, 작업자의 로그(표준 오류)는 서버의 것으로 흘려보냅니다."""
    return subprocess.Popen(  # noqa: S603 - 실행 파일과 인자는 설정에서 온 경로와 고정된 값입니다.
        list(command),
        cwd=working_dir,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )


class _WorkerGoneError(Exception):
    """작업자가 답하지 않고 끝났거나, 답이 약속과 다를 때의 오류."""


class CosyVoiceEngine:
    """
    CosyVoice 2로 도는 음성 합성 엔진.

    @param options: 모델을 올리고 돌리는 방법
    @param spawn: 작업자 프로세스를 띄우는 함수. 테스트에서 바꿔 넣습니다.
    """

    def __init__(self, options: CosyVoiceOptions, *, spawn: Spawn = _spawn_worker) -> None:
        self._options = options
        self._spawn = spawn
        self._process: WorkerProcess | None = None
        self._sample_rate = 0

    def load(self) -> None:
        """
        작업자를 띄우고 모델이 올라올 때까지 기다립니다.

        @raises EngineLoadError: 설정이 비었거나, 파일이 없거나, 작업자가 모델을 올리지 못했을 때
        """
        self._process = self._start()

    def synthesize(self, text: str, speed: float) -> Synthesis:
        """
        문장 하나를 소리로 바꿉니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 빠르기의 배수. 작업자가 설정한 보통 빠르기에 곱합니다.
        @returns: 소리와 표본 주파수
        @raises EngineRunError: 작업자가 처리하지 못했거나 시간 안에 답하지 않았을 때
        """
        process = self._live_process()
        try:
            with self._deadline(process, self._options.request_timeout_seconds):
                _send(process, {"op": "synthesize", "text": text, "speed": speed})
                reply, audio = _receive(process)
        except _WorkerGoneError as error:
            # 죽었거나 붙들린 작업자는 버립니다. 다음 문장에서 다시 띄웁니다.
            self._discard()
            raise EngineRunError("음성 합성 작업자가 답하지 않았습니다") from error

        if reply.get("event") != "audio":
            raise EngineRunError(f"음성 합성에 실패했습니다: {reply.get('message', 'unknown')}")
        return Synthesis(audio=audio, sample_rate=int(reply.get("sample_rate", self._sample_rate)))

    def close(self) -> None:
        """작업자에게 닫으라고 하고, 끝나지 않으면 강제로 끝냅니다."""
        process = self._process
        self._process = None
        if process is None or process.poll() is not None:
            return
        with contextlib.suppress(_WorkerGoneError):
            _send(process, {"op": "close"})
        try:
            process.wait(timeout=_CLOSE_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        _close_pipes(process)

    # ── 작업자 띄우기 ─────────────────────────────────────────

    def _start(self) -> WorkerProcess:
        """
        작업자를 띄우고 준비됐다는 답을 기다립니다.

        @returns: 준비된 작업자
        @raises EngineLoadError: 띄우지 못했거나 모델을 올리지 못했을 때
        """
        command, working_dir = self._build_command()
        try:
            process = self._spawn(command, working_dir)
        except OSError as error:
            raise EngineLoadError(
                f"음성 합성 작업자를 띄우지 못했습니다: {type(error).__name__}"
            ) from error

        try:
            with self._deadline(process, self._options.start_timeout_seconds):
                reply, _audio = _receive(process)
        except _WorkerGoneError as error:
            _end(process)
            raise EngineLoadError("음성 합성 작업자가 모델을 올리지 못하고 끝났습니다") from error

        if reply.get("event") != "ready":
            _end(process)
            raise EngineLoadError(
                f"음성 합성 모델을 올리지 못했습니다: {reply.get('message', 'unknown')}"
            )
        self._sample_rate = int(reply.get("sample_rate", 0))
        logger.info("음성 합성 작업자 준비됨: 표본 주파수 %dHz", self._sample_rate)
        return process

    def _build_command(self) -> tuple[list[str], Path]:
        """
        작업자의 실행 방법을 만듭니다.

        @returns: 실행 방법과 작업 폴더
        @raises EngineLoadError: 설정이 비었거나 필요한 파일이 없을 때
        """
        options = self._options
        if options.python is None or options.repo_dir is None:
            raise EngineLoadError(
                "CosyVoice의 Python과 저장소의 위치가 설정되지 않았습니다 "
                "(FRIDAY_TTS_COSYVOICE_PYTHON, FRIDAY_TTS_COSYVOICE_REPO_DIR)"
            )

        # 없는 파일은 작업자를 띄우기 전에 알려, 무엇이 빠졌는지 로그에서 바로 보이게 합니다.
        required = {
            "CosyVoice의 Python": options.python,
            "CosyVoice 저장소": options.repo_dir,
            "모델 폴더": options.model_dir,
            "기준 음성": options.reference_audio,
            "기준 음성의 글": options.reference_text,
        }
        missing = [name for name, path in required.items() if not path.exists()]
        if missing:
            raise EngineLoadError(f"음성 합성에 필요한 것이 없습니다: {', '.join(missing)}")

        command = [
            str(options.python),
            str(WORKER_PATH),
            "--repo-dir",
            str(options.repo_dir),
            "--model-dir",
            str(options.model_dir),
            "--reference-audio",
            str(options.reference_audio),
            "--reference-text",
            str(options.reference_text),
            "--speed",
            str(options.speed),
        ]
        if options.fp16:
            command.append("--fp16")
        return command, options.repo_dir

    def _live_process(self) -> WorkerProcess:
        """
        살아 있는 작업자를 내줍니다. 죽었으면 다시 띄웁니다.

        @raises EngineRunError: 다시 띄우지 못했을 때
        """
        process = self._process
        if process is not None and process.poll() is None:
            return process

        logger.warning("음성 합성 작업자가 없어 다시 띄웁니다")
        self._process = None
        try:
            started = self._start()
        except EngineLoadError as error:
            raise EngineRunError(str(error)) from error
        self._process = started
        return started

    def _discard(self) -> None:
        """작업자를 버립니다."""
        process = self._process
        self._process = None
        if process is not None:
            _end(process)

    @contextlib.contextmanager
    def _deadline(self, process: WorkerProcess, seconds: float) -> Iterator[None]:
        """
        시간 안에 끝나지 않으면 작업자를 끝냅니다. 그러면 기다리던 읽기가 풀려납니다.

        @param process: 지켜볼 작업자
        @param seconds: 기다리는 시간
        """
        timer = threading.Timer(seconds, process.kill)
        timer.daemon = True
        timer.start()
        try:
            yield
        finally:
            timer.cancel()


def _send(process: WorkerProcess, message: dict[str, Any]) -> None:
    """
    작업자에게 한 줄짜리 JSON을 보냅니다.

    @raises _WorkerGoneError: 통로가 닫혀 있을 때
    """
    if process.stdin is None:
        raise _WorkerGoneError
    try:
        process.stdin.write(json.dumps(message, ensure_ascii=True).encode("ascii") + b"\n")
        process.stdin.flush()
    except (OSError, ValueError) as error:
        raise _WorkerGoneError from error


def _receive(process: WorkerProcess) -> tuple[dict[str, Any], bytes]:
    """
    작업자의 답 하나를 받습니다. 소리가 딸려 있으면 함께 받습니다.

    @returns: 답과 소리(없으면 빈 바이트)
    @raises _WorkerGoneError: 작업자가 끝났거나 답이 약속과 다를 때
    """
    if process.stdout is None:
        raise _WorkerGoneError
    try:
        line = process.stdout.readline()
    except (OSError, ValueError) as error:
        raise _WorkerGoneError from error
    if not line:
        raise _WorkerGoneError

    try:
        reply = json.loads(line)
    except ValueError as error:
        raise _WorkerGoneError from error
    if not isinstance(reply, dict):
        raise _WorkerGoneError

    # 소리가 딸린 답이면 적힌 크기만큼 더 읽습니다.
    size = reply.get("bytes", 0)
    if not isinstance(size, int) or not 0 <= size <= _MAX_AUDIO_BYTES:
        raise _WorkerGoneError
    audio = _read_exactly(process.stdout, size)
    return reply, audio


def _read_exactly(stream: IO[bytes], size: int) -> bytes:
    """
    정해진 크기만큼 읽습니다.

    @raises _WorkerGoneError: 다 읽기 전에 통로가 닫혔을 때
    """
    pieces: list[bytes] = []
    remaining = size
    while remaining > 0:
        try:
            piece = stream.read(remaining)
        except (OSError, ValueError) as error:
            raise _WorkerGoneError from error
        if not piece:
            raise _WorkerGoneError
        pieces.append(piece)
        remaining -= len(piece)
    return b"".join(pieces)


def _end(process: WorkerProcess) -> None:
    """작업자를 강제로 끝내고 끝난 것을 거둡니다."""
    if process.poll() is None:
        process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=_CLOSE_WAIT_SECONDS)
    _close_pipes(process)


def _close_pipes(process: WorkerProcess) -> None:
    """작업자와 잇던 통로를 닫습니다."""
    for pipe in (process.stdin, process.stdout):
        if pipe is not None:
            with contextlib.suppress(OSError, ValueError):
                pipe.close()
