"""
@file input_record_service.py
@description service 계층(SVC-FB-03) — 턴마다 모델에 넣은 입력의 전문을 Data Storage에 남기고, 기한이 지나면 치웁니다(TR-07, TR-13).
@module backend.app.services.input_record_service

전문은 비밀 값을 가린 뒤 압축해 Data Storage에 두고, DB에는 저장 키만 적습니다(규칙 6).
피드백을 모으지 않을 때와 기록하지 않는 대화에서는 남기지 않습니다. 평가나 고친 답이 달린 턴의 것은
보관 기한이 지나도 남깁니다. 남기지 못해도 대화는 이어져야 하므로, 저장 오류는 로그에만 남깁니다.
"""

import asyncio
import gzip
import json
import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from backend.app.repositories.turn_trace_repository import StoredInput, TurnTraceRepository
from backend.app.services.feedback_service import FeedbackService
from harness.loop.trace import TurnInputRecord
from shared.config.settings import FeedbackSettings
from shared.db.engine import SessionFactory, session_scope
from shared.logging.redaction import redact_text
from shared.ports.data_storage import DataStorage, StorageObjectNotFoundError
from shared.storage.keys import InvalidStorageKeyError, StorageKey

logger = logging.getLogger(__name__)

_KIND = "traces"
_FOLDER = "inputs"
_SUFFIX = ".json.gz"
_SECONDS_PER_HOUR = 3600
# 한 번 치울 때 다루는 턴의 수. 남은 것은 같은 차례에 이어서 치웁니다.
_SWEEP_BATCH = 200


def _key_for(turn_id: str) -> StorageKey:
    """
    턴의 입력 전문을 둘 저장 키를 만듭니다.

    @raises InvalidStorageKeyError 턴 번호가 저장 키에 쓸 수 없는 꼴일 때
    """
    return StorageKey(kind=_KIND, name=f"{_FOLDER}/{turn_id}{_SUFFIX}")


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


class InputRecordService:
    """
    입력 기록 서비스. 하네스의 입력 기록 저장소(InputRecordSink)이기도 합니다.

    @param session_factory: DB 세션을 만드는 공장
    @param storage: Data Storage 어댑터
    @param feedback: 피드백 서비스. 이 대화의 것을 모아도 되는지 묻습니다.
    @param settings: 보관 날수와 치우는 간격
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: DataStorage,
        feedback: FeedbackService,
        settings: FeedbackSettings,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._feedback = feedback
        self._settings = settings
        self._now = now
        self._stop = asyncio.Event()
        self._loop: asyncio.Task[None] | None = None

    # ── 남기기와 읽기 ──────────────────────────────────────────

    async def record(self, record: TurnInputRecord) -> None:
        """
        입력 기록 하나를 남깁니다. 대화 밖의 턴, 모으지 않는 대화의 턴은 남기지 않습니다.

        @param record: 하네스가 넘긴 입력 기록
        """
        try:
            await self._record(record)
        except (SQLAlchemyError, OSError, InvalidStorageKeyError):
            logger.warning("턴의 입력 기록을 남기지 못했습니다: %s", record.turn_id, exc_info=True)

    async def _record(self, record: TurnInputRecord) -> None:
        conversation_id = _parse_uuid(record.conversation_id)
        if conversation_id is None or not await self._feedback.collects(conversation_id):
            return

        # 파일을 먼저 쓰고 DB에 키를 적습니다. 실행 기록이 없으면 가리킬 곳이 없으므로 파일을 도로 지웁니다.
        key = _key_for(record.turn_id)
        await self._storage.write_bytes(key, encode_record(record))
        async with session_scope(self._session_factory) as session:
            is_attached = await TurnTraceRepository(session).attach_input(
                record.turn_id, turn_index=record.turn_index, input_key=str(key)
            )
        if not is_attached:
            await self._storage.delete(key)

    async def read(self, turn_id: str) -> TurnInputRecord | None:
        """
        턴의 입력 기록을 읽습니다. 평가 하네스와 내보내기가 씁니다.

        @returns: 입력 기록. 남기지 않았거나 기한이 지나 지웠으면 None
        @raises ValueError 파일이 깨졌을 때
        """
        async with session_scope(self._session_factory) as session:
            input_key = await TurnTraceRepository(session).input_key_of(turn_id)
        if input_key is None:
            return None
        try:
            data = await self._storage.read_bytes(StorageKey.parse(input_key))
        except StorageObjectNotFoundError:
            return None
        return decode_record(data)

    # ── 지우기 ──────────────────────────────────────────────

    async def forget_conversation(self, conversation_id: uuid.UUID) -> None:
        """
        대화에 남긴 입력의 전문을 모두 지웁니다. 수치만 담은 실행 기록은 남습니다.

        기록하지 않는 대화로 정할 때 부릅니다.
        """
        async with session_scope(self._session_factory) as session:
            repository = TurnTraceRepository(session)
            stored = await repository.inputs_of_conversation(conversation_id)
            await repository.clear_inputs([item.turn_id for item in stored])
        await self._delete_files(stored)

    async def delete_conversation(self, conversation_id: uuid.UUID) -> None:
        """대화의 실행 기록과 입력의 전문을 모두 지웁니다. 대화를 지울 때 부릅니다(TR-13)."""
        async with session_scope(self._session_factory) as session:
            repository = TurnTraceRepository(session)
            stored = await repository.inputs_of_conversation(conversation_id)
            await repository.delete_for_conversation(conversation_id)
        await self._delete_files(stored)

    async def sweep(self) -> int:
        """
        보관 기한이 지난 입력의 전문을 치웁니다. 피드백이 달린 턴의 것은 남깁니다.

        @returns: 치운 턴의 수
        """
        cutoff = self._now() - timedelta(days=self._settings.input_retention_days)
        swept = 0
        while True:
            async with session_scope(self._session_factory) as session:
                repository = TurnTraceRepository(session)
                stored = await repository.expired_inputs(before=cutoff, limit=_SWEEP_BATCH)
                await repository.clear_inputs([item.turn_id for item in stored])
            await self._delete_files(stored)
            swept += len(stored)
            if len(stored) < _SWEEP_BATCH:
                return swept

    async def _delete_files(self, stored: Sequence[StoredInput]) -> None:
        """저장 키가 가리키는 파일을 지웁니다. 이미 없는 파일과 틀린 키는 넘어갑니다."""
        for item in stored:
            try:
                await self._storage.delete(StorageKey.parse(item.input_key))
            except (OSError, InvalidStorageKeyError):
                logger.warning("입력 기록의 파일을 지우지 못했습니다: %s", item.turn_id)

    # ── 간격마다 치우기 ─────────────────────────────────────────

    def start(self) -> None:
        """간격마다 치우기 시작합니다. 백엔드가 뜰 때 부릅니다."""
        if self._loop is None:
            self._loop = asyncio.create_task(self._run())

    async def aclose(self) -> None:
        """치우기를 그만둡니다."""
        self._stop.set()
        if self._loop is not None:
            await asyncio.gather(self._loop, return_exceptions=True)

    async def _run(self) -> None:
        """멈추라는 신호가 올 때까지 간격마다 치웁니다. 한 번 실패해도 다음에 다시 합니다."""
        interval = self._settings.input_sweep_hours * _SECONDS_PER_HOUR
        while not self._stop.is_set():
            try:
                swept = await self.sweep()
                if swept:
                    logger.info("보관 기한이 지난 입력 기록 %d건을 치웠습니다", swept)
            except Exception:
                # DB나 디스크가 잠깐 안 되는 것으로 치우기가 영영 멈추지 않게 합니다.
                logger.warning(
                    "입력 기록을 치우지 못했습니다. 다음 간격에 다시 합니다", exc_info=True
                )
            try:
                await asyncio.wait_for(self._stop.wait(), interval)
            except TimeoutError:
                continue


def _parse_uuid(raw: str | None) -> uuid.UUID | None:
    """대화 번호의 글을 읽습니다. 비었거나 꼴이 다르면 None"""
    if raw is None:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None
