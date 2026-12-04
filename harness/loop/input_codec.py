"""
@file input_codec.py
@description 턴 실행(HRN-LOOP) — 턴의 입력 기록을 저장할 바이트로 바꾸고 되돌립니다(TR-07).
@module harness.loop.input_codec

백엔드는 남길 때, 작업 실행기는 학습 데이터 묶음을 만들 때 씁니다. 비밀 값을 가린 뒤 압축합니다.
"""

import gzip
import json
from typing import Any

from pydantic import ValidationError

from harness.loop.trace import TurnInputRecord
from shared.logging.redaction import redact_text


def _redact(value: Any) -> Any:
    """
    JSON으로 바꾼 값을 돌며 글마다 비밀 값을 가립니다. 이름(키)은 그대로 둡니다.

    @param value: JSON 값(사전, 목록, 글, 수 등)
    @returns: 같은 모양에 글만 가린 값
    """
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    return value


def encode_record(record: TurnInputRecord) -> bytes:
    """
    입력 기록을 비밀 값을 가린 압축 JSON으로 바꿉니다.

    @param record: 하네스가 넘긴 입력 기록
    @returns: 저장할 바이트
    """
    redacted = _redact(record.model_dump(mode="json"))
    text = json.dumps(redacted, ensure_ascii=False, separators=(",", ":"))
    return gzip.compress(text.encode("utf-8"))


def decode_record(data: bytes) -> TurnInputRecord:
    """
    저장한 바이트를 입력 기록으로 되돌립니다.

    @raises ValueError 파일이 깨졌거나 모양이 다를 때
    """
    try:
        text = gzip.decompress(data).decode("utf-8")
        return TurnInputRecord.model_validate(json.loads(text))
    except (OSError, EOFError, UnicodeDecodeError, ValidationError) as error:
        raise ValueError("입력 기록을 읽지 못했습니다") from error
