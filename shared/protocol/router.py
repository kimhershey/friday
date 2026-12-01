"""
@file router.py
@description 내부 통신 규약(CMN-PROTO) — 메시지 종류마다 수신 처리기를 등록하고 나눠 주는 도구입니다.
@module shared.protocol.router

연결마다 이 라우터를 하나씩 두고 처리기를 등록합니다. 새 메시지 종류나
새 연결(2단계의 IF-13)은 등록만 더하면 됩니다(PRE-04, PRE-10).
"""

from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ValidationError

from shared.protocol.envelope import Envelope, ProtocolError

type Handler[PayloadT: BaseModel, ContextT] = Callable[
    [PayloadT, Envelope, ContextT], Awaitable[None]
]


class UnknownMessageKindError(ProtocolError):
    """등록되지 않은 종류의 메시지를 받았을 때의 오류."""

    def __init__(self, kind: str) -> None:
        super().__init__("unknown_kind", f"처리기가 없는 메시지 종류입니다: {kind}")
        self.kind = kind


class _Registration[ContextT]:
    """종류 하나에 묶인 내용 모델과 처리기."""

    def __init__(
        self,
        payload_model: type[BaseModel],
        handler: Callable[[BaseModel, Envelope, ContextT], Awaitable[None]],
    ) -> None:
        self.payload_model = payload_model
        self.handler = handler


class MessageRouter[ContextT]:
    """
    받은 봉투를 종류에 맞는 처리기로 넘기는 라우터.

    ContextT는 처리기가 함께 받는 연결 정보(예: 연결 객체)입니다.
    """

    def __init__(self) -> None:
        self._registrations: dict[str, _Registration[ContextT]] = {}

    def register[PayloadT: BaseModel](
        self,
        kind: str,
        payload_model: type[PayloadT],
        handler: Handler[PayloadT, ContextT],
    ) -> None:
        """
        메시지 종류에 처리기를 등록합니다.

        @param kind: 메시지 종류
        @param payload_model: 내용을 검증할 모델
        @param handler: 내용, 봉투, 연결 정보를 받는 처리기
        @raises ValueError: 같은 종류를 두 번 등록할 때
        """
        if kind in self._registrations:
            raise ValueError(f"이미 등록된 메시지 종류입니다: {kind}")
        self._registrations[kind] = _Registration(payload_model, handler)  # type: ignore[arg-type]

    @property
    def kinds(self) -> frozenset[str]:
        """등록된 메시지 종류."""
        return frozenset(self._registrations)

    async def dispatch(self, envelope: Envelope, context: ContextT) -> None:
        """
        봉투를 종류에 맞는 처리기로 넘깁니다.

        @param envelope: 받은 봉투
        @param context: 처리기에 함께 넘길 연결 정보
        @raises UnknownMessageKindError: 처리기가 없는 종류일 때
        @raises ProtocolError: 내용이 모델과 맞지 않을 때
        """
        registration = self._registrations.get(envelope.kind)
        if registration is None:
            raise UnknownMessageKindError(envelope.kind)

        try:
            payload = registration.payload_model.model_validate(envelope.payload)
        except ValidationError as error:
            raise ProtocolError(
                "invalid_payload", f"메시지 내용이 규약과 다릅니다: {envelope.kind}"
            ) from error

        await registration.handler(payload, envelope, context)
