"""
@file __init__.py
@description 내부 통신 규약(CMN-PROTO) — 실행 단위 사이의 메시지 형식과 서비스 토큰을 정의합니다.
@module shared.protocol
"""

from shared.protocol.envelope import PROTOCOL_VERSION, Envelope, ProtocolError
from shared.protocol.router import MessageRouter, UnknownMessageKindError

__all__ = [
    "PROTOCOL_VERSION",
    "Envelope",
    "MessageRouter",
    "ProtocolError",
    "UnknownMessageKindError",
]
