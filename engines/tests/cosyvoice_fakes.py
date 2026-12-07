"""
@file cosyvoice_fakes.py
@description 음성 합성 엔진 테스트가 쓰는 가짜 CosyVoice 저장소를 만듭니다. 작업자 프로세스가 진짜처럼 가져다 씁니다.
@module engines.tests.cosyvoice_fakes
"""

from dataclasses import dataclass
from pathlib import Path

# 가짜 모델의 표본 주파수와, 글자 하나마다 만드는 표본의 수.
FAKE_SAMPLE_RATE = 24_000
SAMPLES_PER_CHARACTER = 100
# 가짜 모델이 문장 끝에 덧붙이는, 범위를 벗어난 표본의 수(잘라 내는지 볼 때 씁니다).
TAIL_SAMPLES = 50

# 가짜 모델이 특별하게 다루는 문장.
TEXT_THAT_KILLS = "죽어"
TEXT_THAT_HANGS = "느림"
TEXT_THAT_FAILS = "오류"

_FAKE_PACKAGE = """
import json
import os
import time

import numpy as np


class _Model:
    sample_rate = 24000

    def __init__(self, model_dir, fp16):
        self.model_dir = model_dir
        self.fp16 = fp16
        if os.path.exists(os.path.join(model_dir, "broken")):
            raise RuntimeError("test failure")

    def add_zero_shot_spk(self, prompt_text, prompt_wav, zero_shot_spk_id):
        record = {"text": prompt_text, "wav": prompt_wav, "id": zero_shot_spk_id, "fp16": self.fp16}
        with open(os.path.join(self.model_dir, "registered.json"), "w", encoding="utf-8") as out:
            json.dump(record, out)
        return True

    def inference_zero_shot(
        self, tts_text, prompt_text, prompt_wav, zero_shot_spk_id="", stream=False, speed=1.0
    ):
        # 진짜 라이브러리처럼 표준 출력에 글을 찍습니다. 주고받는 말에 섞이면 안 됩니다.
        print("synthesis text", len(tts_text), zero_shot_spk_id, speed)
        with open(os.path.join(self.model_dir, "speeds.txt"), "a", encoding="utf-8") as out:
            print(speed, file=out)
        if tts_text == "죽어":
            os._exit(7)
        if tts_text == "느림":
            time.sleep(60)
        if tts_text == "오류":
            raise RuntimeError("secret detail")
        yield {"tts_speech": np.full((1, len(tts_text) * 100), 0.5, dtype=np.float32)}
        yield {"tts_speech": np.full((1, 50), -2.0, dtype=np.float32)}


def AutoModel(**kwargs):
    return _Model(kwargs["model_dir"], kwargs.get("fp16", False))
"""


@dataclass(frozen=True)
class FakeCosyVoice:
    """
    가짜 CosyVoice가 놓인 자리.

    @param repo_dir: 가짜 저장소
    @param model_dir: 가짜 모델 폴더. 가짜 모델이 등록받은 기준 음성을 여기에 적어 둡니다.
    @param reference_audio: 기준 음성 파일
    @param reference_text: 기준 음성의 글이 든 파일
    """

    repo_dir: Path
    model_dir: Path
    reference_audio: Path
    reference_text: Path

    @property
    def registered_path(self) -> Path:
        """가짜 모델이 등록받은 기준 음성을 적어 두는 파일."""
        return self.model_dir / "registered.json"

    def break_model(self) -> None:
        """모델을 올리지 못하게 만듭니다."""
        (self.model_dir / "broken").write_text("", encoding="utf-8")


def make_fake_cosyvoice(
    root: Path, *, reference_text: str = "안녕하세요, 프라이데이입니다."
) -> FakeCosyVoice:
    """
    가짜 CosyVoice 저장소, 모델 폴더, 기준 음성을 만듭니다.

    @param root: 만들 자리(빈 폴더)
    @param reference_text: 기준 음성의 글
    @returns: 만든 자리
    """
    repo_dir = root / "CosyVoice"
    package_dir = repo_dir / "cosyvoice" / "cli"
    package_dir.mkdir(parents=True)
    (repo_dir / "cosyvoice" / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "cosyvoice.py").write_text(_FAKE_PACKAGE, encoding="utf-8")

    model_dir = root / "model"
    model_dir.mkdir()
    reference_audio = root / "reference.wav"
    reference_audio.write_bytes(b"RIFF")
    reference_text_path = root / "reference.txt"
    reference_text_path.write_text(reference_text + "\n", encoding="utf-8")
    return FakeCosyVoice(
        repo_dir=repo_dir,
        model_dir=model_dir,
        reference_audio=reference_audio,
        reference_text=reference_text_path,
    )


def expected_audio(text: str) -> bytes:
    """가짜 모델이 그 문장으로 만드는 소리(16비트 정수 PCM)."""
    body = (16383).to_bytes(2, "little", signed=True) * (len(text) * SAMPLES_PER_CHARACTER)
    tail = (-32767).to_bytes(2, "little", signed=True) * TAIL_SAMPLES
    return body + tail
