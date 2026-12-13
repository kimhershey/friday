"""
@file test_cosyvoice_worker.py
@description CosyVoice 작업자 프로세스의 주고받는 말과 소리 변환, 다른 Python에서 도는 조건을 확인합니다.
@module engines.tests.test_cosyvoice_worker
"""

import ast
import io
import json
import logging
import os
import sys

import numpy as np
import pytest

from engines.tts import cosyvoice_worker
from engines.tts.cosyvoice_engine import WORKER_PATH
from engines.tts.cosyvoice_worker import quiet_library_output, serve, to_pcm16


class _Voice:
    """글자 수만큼의 소리를 내는 가짜 모델."""

    sample_rate = 24_000

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.speeds: list[float] = []

    def speak(self, text: str, speed: float) -> bytes:
        self.texts.append(text)
        self.speeds.append(speed)
        if text == "오류":
            raise RuntimeError("비밀스러운 내부 사정")
        return b"\x01\x00" * len(text)


def _request(**fields: object) -> bytes:
    return json.dumps(fields).encode() + b"\n"


def _run(voice: _Voice, *requests: bytes) -> io.BytesIO:
    """요청을 차례로 넣어 작업자를 돌리고, 답이 쌓인 통로를 처음으로 감아 돌려줍니다."""
    replies = io.BytesIO()
    serve(voice, io.BytesIO(b"".join(requests)), replies)
    replies.seek(0)
    return replies


def _read_reply(replies: io.BytesIO) -> tuple[dict[str, object], bytes]:
    reply = json.loads(replies.readline())
    size = reply.get("bytes", 0)
    return reply, replies.read(size)


def test_the_worker_file_runs_on_the_cosyvoice_python() -> None:
    source = WORKER_PATH.read_text(encoding="utf-8")

    # CosyVoice의 Python은 3.10입니다. 그 뒤에 생긴 문법을 쓰면 여기서 걸립니다.
    tree = ast.parse(source, feature_version=(3, 10))

    # 프라이데이의 다른 코드와 그쪽 환경에 없는 패키지를 가져오지 않습니다.
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])
    outside = imported - set(sys.stdlib_module_names)
    assert outside == {"numpy", "cosyvoice"}


def test_float_pieces_become_one_pcm16_sound() -> None:
    pieces = [
        np.array([[0.0, 0.5, -0.5]], dtype=np.float32),
        # 범위를 벗어난 값은 잘라 냅니다. 넘치면 큰 잡음이 됩니다.
        np.array([2.0, -2.0], dtype=np.float32),
    ]

    audio = to_pcm16(pieces)

    assert np.frombuffer(audio, dtype="<i2").tolist() == [0, 16383, -16383, 32767, -32767]


def test_no_pieces_make_an_empty_sound() -> None:
    assert to_pcm16([]) == b""


def test_the_worker_says_ready_and_answers_each_sentence_with_its_sound() -> None:
    voice = _Voice()

    replies = _run(
        voice, _request(op="synthesize", text="안녕"), _request(op="synthesize", text="네")
    )

    assert _read_reply(replies) == ({"event": "ready", "sample_rate": 24_000}, b"")
    assert _read_reply(replies) == (
        {"event": "audio", "sample_rate": 24_000, "bytes": 4},
        b"\x01\x00\x01\x00",
    )
    assert _read_reply(replies) == (
        {"event": "audio", "sample_rate": 24_000, "bytes": 2},
        b"\x01\x00",
    )
    assert voice.texts == ["안녕", "네"]
    # 빠르기를 적지 않은 요청은 보통 빠르기입니다.
    assert voice.speeds == [1.0, 1.0]


def test_the_worker_passes_the_speed_of_each_sentence_to_the_model() -> None:
    voice = _Voice()

    _run(voice, _request(op="synthesize", text="안녕", speed=0.8))

    assert voice.speeds == [0.8]


def test_a_sentence_that_fails_is_answered_without_its_details_and_the_worker_goes_on() -> None:
    voice = _Voice()

    replies = _run(
        voice, _request(op="synthesize", text="오류"), _request(op="synthesize", text="네")
    )
    _read_reply(replies)
    failed, _ = _read_reply(replies)
    after, _ = _read_reply(replies)

    # 까닭은 종류만 알리고, 자세한 내용은 작업자의 로그에만 남깁니다.
    assert failed == {"event": "error", "message": "RuntimeError"}
    assert after["event"] == "audio"


def test_requests_that_do_not_follow_the_rules_are_refused() -> None:
    voice = _Voice()

    replies = _run(
        voice,
        b"not json\n",
        b"[1, 2]\n",
        _request(op="synthesize"),
        _request(op="unknown", text="안녕"),
        _request(op="synthesize", text="안녕", speed="빠르게"),
        _request(op="synthesize", text="안녕", speed=0),
    )
    _read_reply(replies)

    for _ in range(6):
        assert _read_reply(replies) == ({"event": "error", "message": "bad_request"}, b"")
    assert voice.texts == []


def test_the_worker_stops_when_told_to_close() -> None:
    voice = _Voice()

    replies = _run(voice, _request(op="close"), _request(op="synthesize", text="안녕"))
    _read_reply(replies)

    # 닫으라는 말 뒤의 요청은 다루지 않습니다.
    assert replies.read() == b""
    assert voice.texts == []


def test_options_are_read_from_arguments() -> None:
    options = cosyvoice_worker.parse_options(
        [
            "--repo-dir",
            "repo",
            "--model-dir",
            "model",
            "--reference-audio",
            "voice.wav",
            "--reference-text",
            "voice.txt",
            "--speed",
            "1.1",
            "--fp16",
        ]
    )

    assert (options.repo_dir, options.model_dir) == ("repo", "model")
    assert (options.reference_audio, options.reference_text) == ("voice.wav", "voice.txt")
    assert options.speed == 1.1
    assert options.fp16 is True


def test_library_chatter_is_quieted(monkeypatch: pytest.MonkeyPatch) -> None:
    # 문장마다 남기는 기록과 진행 막대가 콘솔 창에 찍히지 않게 합니다.
    root = logging.getLogger()
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.delenv("TQDM_DISABLE", raising=False)

    quiet_library_output()

    assert os.environ["TQDM_DISABLE"] == "1"
    assert root.level == logging.ERROR
