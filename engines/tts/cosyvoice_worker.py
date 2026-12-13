"""
@file cosyvoice_worker.py
@description 음성 합성 서버 — CosyVoice 2를 돌리는 작업자 프로세스입니다. 음성 합성 서버가 CosyVoice의 Python으로 띄웁니다.
@module engines.tts.cosyvoice_worker

CosyVoice는 자기 Python 환경(3.10)과 묶여 있어 프라이데이의 환경에 함께 깔 수 없습니다. 그래서 이 파일만
그쪽 Python으로 돌리고, 표준 입출력으로 문장과 소리를 주고받습니다.

- 이 파일은 프라이데이의 다른 코드를 가져오지 않고, Python 3.10에서 도는 문법만 씁니다.
- 주고받는 말은 한 줄짜리 JSON이고, 소리는 그 줄 바로 뒤에 바이트 그대로 붙습니다.
  작업자 → 서버: `{"event": "ready", "sample_rate": 24000}`, `{"event": "audio", "sample_rate": 24000, "bytes": N}` + N바이트,
  `{"event": "error", "message": "..."}`
  서버 → 작업자: `{"op": "synthesize", "text": "..."}`, `{"op": "close"}`
- 라이브러리가 표준 출력에 찍는 글이 섞이지 않게, 표준 출력은 표준 오류로 돌려 두고 따로 잡아 둔 통로로만 답합니다.
"""

import argparse
import json
import logging
import os
import sys
import traceback
from pathlib import Path
from typing import Any, BinaryIO, Protocol

# 기준 음성을 CosyVoice에 등록해 두는 이름.
SPEAKER_ID = "friday"
# 16비트 정수의 가장 큰 값. 소수로 된 소리(-1~1)에 곱해 정수로 바꿉니다.
_PCM_PEAK = 32767


class Voice(Protocol):
    """문장을 소리로 바꾸는 모델의 모양. 시험에서는 가짜로 바꿉니다."""

    sample_rate: int

    def speak(self, text: str, speed: float) -> bytes:
        """
        문장 하나를 16비트 정수, 한 채널의 PCM 소리로 바꿉니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 빠르기의 배수(1이 설정한 보통 빠르기)
        """
        ...


def to_pcm16(pieces: Any) -> bytes:
    """
    모델이 낸 소리 조각들을 16비트 정수 PCM으로 바꿔 잇습니다.

    @param pieces: 소리 조각의 묶음. 조각은 -1~1의 소수가 든 배열이나 텐서(모양 [1, N] 또는 [N])입니다.
    @returns: 16비트 정수, 한 채널의 PCM 소리
    """
    import numpy as np

    converted = []
    for piece in pieces:
        # 텐서는 GPU에서 내려 배열로 바꿉니다.
        values = piece.detach().cpu().numpy() if hasattr(piece, "detach") else piece
        samples = np.asarray(values, dtype=np.float32).reshape(-1)
        clipped = np.clip(samples, -1.0, 1.0)
        converted.append((clipped * _PCM_PEAK).astype("<i2").tobytes())
    return b"".join(converted)


class CosyVoiceVoice:
    """CosyVoice 2 모델에 기준 음성을 등록해 두고 그 목소리로 말하는 구현."""

    def __init__(self, model: Any, speed: float) -> None:
        """
        @param model: CosyVoice의 모델. 기준 음성이 `SPEAKER_ID`로 등록돼 있어야 합니다.
        @param speed: 보통으로 삼는 말하는 빠르기(1이 모델의 빠르기)
        """
        self._model = model
        self._speed = speed
        self.sample_rate = int(model.sample_rate)

    def speak(self, text: str, speed: float) -> bytes:
        outputs = self._model.inference_zero_shot(
            text, "", "", zero_shot_spk_id=SPEAKER_ID, stream=False, speed=self._speed * speed
        )
        return to_pcm16(output["tts_speech"] for output in outputs)


# CosyVoice가 문장마다 남기는 기록("synthesis text ...", "yield speech len ...")과 진행 막대를 끕니다.
# 콘솔 창에 계속 찍히고, 읽을 문장이 그대로 드러나기 때문입니다. 오류는 그대로 남깁니다.
_LIBRARY_LOG_LEVEL = logging.ERROR


def quiet_library_output() -> None:
    """CosyVoice와 그것이 쓰는 라이브러리의 잔소리를 끕니다. CosyVoice를 가져오기 전에 부릅니다."""
    # 진행 막대(tqdm)는 이 환경변수를 보면 그리지 않습니다.
    os.environ["TQDM_DISABLE"] = "1"
    logging.getLogger().setLevel(_LIBRARY_LOG_LEVEL)


def load_voice(options: argparse.Namespace) -> CosyVoiceVoice:
    """
    CosyVoice 2 모델을 올리고 기준 음성을 등록합니다.

    @param options: 실행 인자(받아 둔 CosyVoice 저장소, 모델 폴더, 기준 음성과 그 글)
    @returns: 말할 준비가 된 구현
    """
    # CosyVoice는 깔리는 패키지가 아니라 받아 둔 저장소에서 가져옵니다.
    repo_dir = Path(options.repo_dir)
    sys.path.insert(0, str(repo_dir / "third_party" / "Matcha-TTS"))
    sys.path.insert(0, str(repo_dir))
    quiet_library_output()
    from cosyvoice.cli.cosyvoice import AutoModel

    # CosyVoice는 가져올 때 기록의 문턱을 DEBUG로 내리므로, 가져온 뒤에 다시 올립니다.
    logging.getLogger().setLevel(_LIBRARY_LOG_LEVEL)

    reference_text = Path(options.reference_text).read_text(encoding="utf-8").strip()
    if not reference_text:
        raise ValueError("기준 음성의 글이 비어 있습니다")

    model = AutoModel(model_dir=options.model_dir, fp16=options.fp16)
    model.add_zero_shot_spk(reference_text, options.reference_audio, SPEAKER_ID)
    return CosyVoiceVoice(model, options.speed)


def write_message(channel: BinaryIO, message: "dict[str, Any]", payload: bytes = b"") -> None:
    """
    한 줄짜리 JSON과, 있으면 그 뒤의 바이트를 보냅니다.

    @param channel: 보낼 통로
    @param message: 보낼 말
    @param payload: 말 뒤에 붙일 바이트(소리)
    """
    channel.write(json.dumps(message, ensure_ascii=True).encode("ascii") + b"\n")
    if payload:
        channel.write(payload)
    channel.flush()


def serve(voice: Voice, requests: BinaryIO, replies: BinaryIO) -> None:
    """
    요청을 한 줄씩 받아 답합니다. 닫으라는 말을 받거나 통로가 닫히면 돌아옵니다.

    @param voice: 문장을 소리로 바꾸는 모델
    @param requests: 요청이 오는 통로
    @param replies: 답을 보내는 통로
    """
    write_message(replies, {"event": "ready", "sample_rate": voice.sample_rate})
    for line in requests:
        try:
            request = json.loads(line)
            operation = request.get("op")
        except (ValueError, AttributeError):
            write_message(replies, {"event": "error", "message": "bad_request"})
            continue

        if operation == "close":
            return
        # 빠르기를 적지 않은 요청은 보통 빠르기로 말합니다.
        speed = request.get("speed", 1.0)
        is_speed_valid = type(speed) in (int, float) and speed > 0
        is_text_valid = isinstance(request.get("text"), str)
        if operation != "synthesize" or not is_text_valid or not is_speed_valid:
            write_message(replies, {"event": "error", "message": "bad_request"})
            continue

        # 문장 하나에서 난 오류로 작업자가 죽지 않게 합니다. 자세한 까닭은 표준 오류에 남깁니다.
        try:
            audio = voice.speak(request["text"], float(speed))
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            write_message(replies, {"event": "error", "message": type(error).__name__})
            continue
        write_message(
            replies,
            {"event": "audio", "sample_rate": voice.sample_rate, "bytes": len(audio)},
            audio,
        )


def take_reply_channel() -> BinaryIO:
    """
    답을 보낼 통로를 따로 잡아 두고, 표준 출력은 표준 오류로 돌립니다.

    @returns: 답만 흐르는 통로
    """
    channel = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    return channel


def parse_options(arguments: "list[str]") -> argparse.Namespace:
    """실행 인자를 읽습니다."""
    parser = argparse.ArgumentParser(description="FRIDAY CosyVoice worker")
    parser.add_argument("--repo-dir", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--reference-audio", required=True)
    parser.add_argument("--reference-text", required=True)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--fp16", action="store_true")
    return parser.parse_args(arguments)


def main(arguments: "list[str]") -> int:
    """
    모델을 올리고 요청을 받습니다.

    @param arguments: 실행 인자
    @returns: 종료 코드. 모델을 올리지 못했으면 1
    """
    options = parse_options(arguments)
    replies = take_reply_channel()
    try:
        voice = load_voice(options)
    except Exception as error:
        traceback.print_exc(file=sys.stderr)
        write_message(replies, {"event": "failed", "message": type(error).__name__})
        return 1
    serve(voice, sys.stdin.buffer, replies)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
