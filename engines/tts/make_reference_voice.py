"""
@file make_reference_voice.py
@description 프라이데이의 목소리가 될 기준 음성을 다른 오픈소스 음성 합성(MeloTTS)으로 만들어 Data Storage에 둡니다.
@module engines.tts.make_reference_voice

CosyVoice 2는 짧은 기준 음성과 그 글을 받아 그 목소리로 말합니다. 이 명령은 MeloTTS의 한국어 목소리로
문장 하나를 읽혀 기준 음성(`voice.wav`)과 그 글(`voice.txt`)을 만듭니다.

- MeloTTS를 깐 Python으로 돌립니다: `<MeloTTS의 python> engines/tts/make_reference_voice.py`
- 프라이데이의 다른 코드를 가져오지 않고, 오래된 Python에서도 도는 문법만 씁니다.
- 만든 파일은 Git에 올리지 않습니다. 다른 녹음으로 바꾸려면 같은 이름의 두 파일을 바꿔 넣으면 됩니다.
"""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
# Data Storage의 기본 루트(`FRIDAY_STORAGE_ROOT`)와, 기준 음성의 기본 저장 키가 가리키는 폴더.
DEFAULT_STORAGE_ROOT = PROJECT_ROOT / "var" / "storage"
REFERENCE_DIR = Path("speech") / "reference"
AUDIO_NAME = "voice.wav"
TEXT_NAME = "voice.txt"
# 기준 음성으로 읽힐 문장. 5~10초쯤이 되게 둡니다.
DEFAULT_TEXT = "안녕하세요, 저는 프라이데이입니다. 필요한 일이 있으면 편하게 말씀해 주세요."

# 글과 저장할 자리를 받아 소리 파일을 만드는 함수.
AudioMaker = Callable[[str, Path], None]


def build_melo_maker(speed: float, device: str) -> AudioMaker:
    """
    MeloTTS의 한국어 목소리로 소리 파일을 만드는 함수를 돌려줍니다.

    @param speed: 말하는 빠르기(1이 보통)
    @param device: 돌릴 장치(auto, cpu, cuda)
    @returns: 글과 저장할 자리를 받아 소리 파일을 만드는 함수
    """

    def _make(text: str, path: Path) -> None:
        from melo.api import TTS

        model = TTS(language="KR", device=device)
        speaker_ids = model.hps.data.spk2id
        model.tts_to_file(text, speaker_ids["KR"], str(path), speed=speed)

    return _make


def write_reference(storage_root: Path, text: str, make_audio: AudioMaker) -> Path:
    """
    기준 음성과 그 글을 Data Storage에 씁니다.

    @param storage_root: Data Storage의 루트
    @param text: 기준 음성으로 읽힐 문장
    @param make_audio: 소리 파일을 만드는 함수
    @returns: 두 파일을 쓴 폴더
    @raises ValueError: 문장이 비어 있을 때
    @raises RuntimeError: 소리 파일이 만들어지지 않았을 때
    """
    sentence = text.strip()
    if not sentence:
        raise ValueError("기준 음성으로 읽힐 문장이 비어 있습니다")

    target_dir = storage_root / REFERENCE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    audio_path = target_dir / AUDIO_NAME

    # 소리를 먼저 만들고, 잘 만들어졌을 때만 글을 씁니다. 둘이 어긋나면 목소리가 이상해집니다.
    make_audio(sentence, audio_path)
    if not audio_path.is_file() or audio_path.stat().st_size == 0:
        raise RuntimeError("기준 음성 파일이 만들어지지 않았습니다")
    (target_dir / TEXT_NAME).write_text(sentence + "\n", encoding="utf-8")
    return target_dir


def parse_options(arguments: list[str]) -> argparse.Namespace:
    """실행 인자를 읽습니다."""
    parser = argparse.ArgumentParser(description="FRIDAY의 기준 음성을 MeloTTS로 만듭니다.")
    parser.add_argument("--text", default=DEFAULT_TEXT, help="기준 음성으로 읽힐 문장")
    parser.add_argument(
        "--storage-root",
        type=Path,
        default=DEFAULT_STORAGE_ROOT,
        help="Data Storage의 루트(.env의 FRIDAY_STORAGE_ROOT를 바꿨으면 같은 값을 적습니다)",
    )
    parser.add_argument("--speed", type=float, default=1.0, help="말하는 빠르기(1이 보통)")
    parser.add_argument("--device", default="auto", help="돌릴 장치(auto, cpu, cuda)")
    return parser.parse_args(arguments)


def main(arguments: list[str]) -> int:
    """
    기준 음성을 만듭니다.

    @param arguments: 실행 인자
    @returns: 종료 코드
    """
    options = parse_options(arguments)
    try:
        target_dir = write_reference(
            options.storage_root, options.text, build_melo_maker(options.speed, options.device)
        )
    except ImportError:
        sys.stderr.write(
            "MeloTTS를 찾지 못했습니다. MeloTTS를 깐 Python으로 이 명령을 돌려 주세요.\n"
        )
        return 1
    sys.stdout.write(f"기준 음성을 만들었습니다: {target_dir}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
