"""
@file model_upload_service.py
@description 모델 관리(SVC-MODEL-02) — 화면이 올리는 모델 파일을 받아 Data Storage에 넣습니다(IF-10).
@module backend.app.services.model_upload_service

화면이 백엔드에 직접 닿는 길은 이것 하나입니다(규칙 1). 웹 서버가 권한을 확인한 요청에만
한 번 쓰고 버리는 짧은 표를 내주고, 올리는 요청은 그 표로 다시 확인합니다(규칙 8).
표는 이 프로세스의 메모리에만 두고, 원문이 아니라 해시로 간직합니다.
파일을 다 받으면 검증은 작업으로 넘깁니다(규칙 4).
"""

import hashlib
import logging
import secrets
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.models import UploadRequestBody, UploadResult, UploadTicketView
from backend.app.services.model_service import IMPORT_PAYLOAD_MODEL_ID, ModelService
from shared.config.settings import UploadLinkSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.domain.jobs import JobKind
from shared.domain.models import ModelFormat, ModelStatus, OriginKind
from shared.ports.data_storage import DataStorage
from shared.storage.keys import model_file_key

logger = logging.getLogger(__name__)

UPLOAD_PATH_TEMPLATE = "/uploads/models/{model_id}"

_TOKEN_BYTES = 32


@dataclass(frozen=True)
class _Ticket:
    """
    올리기 표 하나.

    @param model_id: 이 표로 올릴 수 있는 모델
    @param size_bytes: 올리겠다고 한 크기
    @param model_format: 파일 형식
    @param expires_at: 표가 끝나는 시각
    """

    model_id: uuid.UUID
    size_bytes: int
    model_format: ModelFormat
    expires_at: datetime


class _UploadSizeError(Exception):
    """올린 양이 약속한 크기를 넘었을 때의 오류."""


def _digest(token: str) -> str:
    """표의 원문 대신 간직할 해시를 만듭니다."""
    return hashlib.sha256(token.encode()).hexdigest()


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ModelUploadService:
    """
    모델 파일 올리기 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터
    @param models: 모델 등록부 서비스
    @param settings: 표의 수명과 크기 한도
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: DataStorage,
        models: ModelService,
        settings: UploadLinkSettings,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._models = models
        self._settings = settings
        self._now = now
        self._tickets: dict[str, _Ticket] = {}

    async def open_upload(self, body: UploadRequestBody) -> UploadTicketView:
        """
        올릴 모델을 등록하고 올리기 표를 내줍니다. 웹 서버만 부를 수 있습니다.

        @param body: 모델의 이름과 종류, 파일 이름과 크기, 라이선스
        @returns 등록된 모델과 표
        @raises ApiError 파일이 한도보다 클 때(413), 이름이 겹칠 때(409)
        """
        if body.size_bytes > self._settings.max_bytes:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "upload_too_large",
                "한 번에 올릴 수 있는 크기를 넘습니다",
                data={"max_bytes": self._settings.max_bytes},
            )

        model_id = await self._models.register_upload(body)

        # 표의 원문은 이 응답으로만 나가고, 여기에는 해시만 남깁니다.
        self._drop_expired()
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        expires_at = self._now() + timedelta(seconds=self._settings.ticket_seconds)
        self._tickets[_digest(token)] = _Ticket(
            model_id=model_id,
            size_bytes=body.size_bytes,
            model_format=body.model_format,
            expires_at=expires_at,
        )
        return UploadTicketView(
            model=await self._models.get_model(model_id),
            upload_path=UPLOAD_PATH_TEMPLATE.format(model_id=model_id),
            token=token,
            expires_at=expires_at,
        )

    async def receive(
        self,
        model_id: uuid.UUID,
        token: str | None,
        chunks: AsyncIterator[bytes],
        *,
        content_length: int | None,
    ) -> UploadResult:
        """
        표를 확인하고 파일을 받아 Data Storage에 넣은 뒤, 검증 작업을 큐에 넣습니다.

        @param model_id: 올릴 모델의 번호
        @param token: 요청이 내민 표
        @param chunks: 파일의 조각
        @param content_length: 요청이 밝힌 본문의 크기. 없으면 None
        @returns 받은 크기와 검증 작업의 번호
        @raises ApiError 표가 없거나 틀리거나 끝났을 때(401), 크기가 약속과 다를 때(400)
        """
        ticket = self._take_ticket(model_id, token)

        # 본문을 받기 전에 알 수 있는 어긋남은 먼저 거릅니다.
        if content_length is not None and content_length != ticket.size_bytes:
            await self._fail(model_id, "upload_size_mismatch")
            raise self._size_mismatch(ticket.size_bytes, content_length)

        # 파일을 받습니다. 끝까지 받은 뒤에만 저장 키가 보입니다.
        key = model_file_key(str(model_id), ticket.model_format.value)
        try:
            stored = await self._storage.write_stream(key, self._limited(chunks, ticket.size_bytes))
        except _UploadSizeError as error:
            await self._fail(model_id, "upload_size_mismatch")
            raise self._size_mismatch(ticket.size_bytes, None) from error
        except Exception:
            # 연결이 끊기거나 디스크 오류가 나면 등록부에 실패로 남기고 그대로 올립니다.
            await self._fail(model_id, "upload_interrupted")
            raise

        # 약속한 크기보다 적게 왔으면 받은 파일을 버립니다.
        if stored.size_bytes != ticket.size_bytes:
            await self._storage.delete(key)
            await self._fail(model_id, "upload_size_mismatch")
            raise self._size_mismatch(ticket.size_bytes, stored.size_bytes)

        # 등록부에 저장 키를 적고 검증 작업을 큐에 넣습니다.
        async with session_scope(self._session_factory) as session:
            await ModelsRepository(session).update_fields(
                model_id, storage_key=str(key), size_bytes=stored.size_bytes
            )
            job = await JobsRepository(session).create(
                JobKind.MODEL_IMPORT,
                {
                    IMPORT_PAYLOAD_MODEL_ID: str(model_id),
                    "source": OriginKind.LOCAL_FILE.value,
                },
            )
            job_id = job.id
        logger.info("모델 파일을 받았습니다: %s (%d바이트)", model_id, stored.size_bytes)
        return UploadResult(model_id=model_id, size_bytes=stored.size_bytes, job_id=job_id)

    # ── 안쪽 ─────────────────────────────────────────────

    def _drop_expired(self) -> None:
        """끝난 표를 버립니다."""
        now = self._now()
        expired = [digest for digest, ticket in self._tickets.items() if ticket.expires_at <= now]
        for digest in expired:
            del self._tickets[digest]

    def _take_ticket(self, model_id: uuid.UUID, token: str | None) -> _Ticket:
        """표를 확인하고 꺼냅니다. 꺼낸 표는 다시 쓸 수 없습니다."""
        invalid = ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "upload_ticket_invalid",
            "올리기 표가 없거나 맞지 않거나 끝났습니다",
        )
        if not token:
            raise invalid
        digest = _digest(token)
        ticket = self._tickets.get(digest)
        if ticket is None or ticket.model_id != model_id:
            raise invalid

        # 맞는 표는 여기서 없앱니다. 끝난 표도 함께 사라집니다.
        del self._tickets[digest]
        if ticket.expires_at <= self._now():
            raise invalid
        return ticket

    @staticmethod
    async def _limited(chunks: AsyncIterator[bytes], limit: int) -> AsyncIterator[bytes]:
        """조각을 그대로 넘기되, 약속한 크기를 넘으면 멈춥니다."""
        received = 0
        async for chunk in chunks:
            received += len(chunk)
            if received > limit:
                raise _UploadSizeError
            yield chunk

    @staticmethod
    def _size_mismatch(expected: int, received: int | None) -> ApiError:
        data: dict[str, int | str] = {"expected_bytes": expected}
        if received is not None:
            data["received_bytes"] = received
        return ApiError(
            status.HTTP_400_BAD_REQUEST,
            "upload_size_mismatch",
            "올린 파일의 크기가 약속한 크기와 다릅니다",
            data=data,
        )

    async def _fail(self, model_id: uuid.UUID, reason: str) -> None:
        """올리기가 실패한 모델을 등록부에 실패로 남깁니다."""
        async with session_scope(self._session_factory) as session:
            await ModelsRepository(session).set_status(model_id, ModelStatus.FAILED, reason)
