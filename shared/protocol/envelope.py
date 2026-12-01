"""
@file envelope.py
@description 내부 통신 규약(CMN-PROTO) — 모든 연결이 함께 쓰는 메시지 봉투입니다.
@module shared.protocol.envelope

메시지마다 종류(kind)와 규약 버전(version)을 넣어, 연결과 메시지 종류를
나중에 더해도 기존 코드를 고치지 않게 합니다(PRE-04).
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# 규약 버전. 서로 맞지 않는 변경을 할 때만 올립니다.
PROTOCOL_VERSION = 1


class ProtocolError(Exception):
    """받은 메시지가 규약에 맞지 않을 때의 오류."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class Envelope(BaseModel):
    """
    실행 단위 사이를 오가는 메시지 하나.

    @param kind: 메시지 종류(예: host.hello)
    @param version: 보낸 쪽의 규약 버전
    @param id: 메시지 식별 값. 응답이 어느 요청의 것인지 맞출 때 씁니다.
    @param reply_to: 이 메시지가 답하는 요청의 식별 값
    @param sent_at: 보낸 시각(UTC)
    @param payload: 종류별 내용
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str = Field(min_length=1, max_length=100)
    version: int = PROTOCOL_VERSION
    id: str = Field(default_factory=lambda: uuid4().hex)
    reply_to: str | None = None
    sent_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def wrap(cls, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> "Envelope":
        """
        내용 모델을 봉투에 담습니다.

        @param kind: 메시지 종류
        @param payload: 종류별 내용 모델
        @param reply_to: 답하는 요청의 식별 값
        @returns: 보낼 수 있는 봉투
        """
        return cls(kind=kind, payload=payload.model_dump(mode="json"), reply_to=reply_to)

    @classmethod
    def decode(cls, raw: str | bytes) -> "Envelope":
        """
        받은 글을 봉투로 풉니다. 형식이 틀리거나 버전이 다르면 오류를 냅니다.

        @param raw: 연결에서 받은 JSON 글
        @returns: 검증된 봉투
        @raises ProtocolError: 형식이 틀리거나 규약 버전이 다를 때
        """
        try:
            envelope = cls.model_validate_json(raw)
        except ValidationError as error:
            raise ProtocolError("invalid_envelope", "메시지 형식이 규약과 다릅니다") from error

        if envelope.version != PROTOCOL_VERSION:
            raise ProtocolError(
                "version_mismatch",
                f"규약 버전이 다릅니다(받은 값 {envelope.version}, 기대 값 {PROTOCOL_VERSION})",
            )
        return envelope

    def encode(self) -> str:
        """
        봉투를 연결로 보낼 JSON 글로 바꿉니다.

        @returns: JSON 글
        """
        return self.model_dump_json()
