"""
@file test_trace_store.py
@description 기록 저장소 파일이 OpenJarvis 1.0.4가 읽는 모양(테이블, 열의 순서, 검색 색인)으로 만들어지는지 확인합니다.
@module scheduler.tests.test_trace_store

OpenJarvis의 `TraceStore`는 `SELECT *`로 읽어 열의 자리(번호)로 값을 꺼내므로, 열의 순서까지 봅니다.
"""

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scheduler.jobs.dataset_export.bundle import BundleSample, TurnMaterial, build_sample
from scheduler.jobs.dataset_export.trace_store import TraceStoreError, TraceStoreWriter
from shared.db.repositories.export_read_repository import ConfirmedPair
from shared.privacy.scan import PrivacyScanner

_TRACE_COLUMNS = [
    "id",
    "trace_id",
    "query",
    "agent",
    "model",
    "engine",
    "result",
    "outcome",
    "feedback",
    "started_at",
    "ended_at",
    "total_tokens",
    "total_latency_seconds",
    "metadata",
    "messages",
]
_STEP_COLUMNS = [
    "id",
    "trace_id",
    "step_index",
    "step_type",
    "timestamp",
    "duration_seconds",
    "input",
    "output",
    "metadata",
]


def _sample(question: str, answer: str) -> BundleSample:
    pair = ConfirmedPair(
        sample_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        turn_index=0,
        question=question,
        answer=answer,
        corrected_text=None,
        score=1.0,
        answered_at=datetime(2026, 12, 3, 9, 0, tzinfo=UTC),
    )
    sample = build_sample(TurnMaterial(pair=pair), PrivacyScanner())
    assert sample is not None
    return sample


def _columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]


def test_file_has_the_openjarvis_tables_and_column_order(tmp_path: Path) -> None:
    path = tmp_path / "traces.db"
    writer = TraceStoreWriter(path)
    writer.add(_sample("서울 날씨 알려 줘", "맑습니다."))
    writer.close()

    with closing(sqlite3.connect(path)) as connection:
        assert _columns(connection, "traces") == _TRACE_COLUMNS
        assert _columns(connection, "trace_steps") == _STEP_COLUMNS
        names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')"
            )
        }
        assert {"traces", "trace_steps", "traces_fts", "traces_fts_ai"} <= names


def test_rows_read_back_the_way_openjarvis_reads_them(tmp_path: Path) -> None:
    path = tmp_path / "traces.db"
    sample = _sample("서울 날씨 알려 줘", "맑습니다.")
    writer = TraceStoreWriter(path)
    writer.add(sample)
    writer.add(_sample("안녕", "안녕하세요."))
    writer.close()
    assert writer.count == 2

    with closing(sqlite3.connect(path)) as connection:
        # OpenJarvis의 학습기가 쌍을 뽑을 때 보는 값: 점수 0.7 이상, 결과 success.
        rows = connection.execute(
            "SELECT * FROM traces WHERE outcome = ? ORDER BY started_at DESC LIMIT ?",
            ("success", 100),
        ).fetchall()
        assert len(rows) == 2
        row = next(item for item in rows if item[1] == sample.trace_id)
        assert row[2] == "서울 날씨 알려 줘"
        assert row[3] == "friday"
        assert row[6] == "맑습니다."
        assert row[7] == "success"
        assert row[8] == 1.0
        assert json.loads(row[13])["sample_id"] == str(sample.sample_id)
        assert json.loads(row[14])[-1] == {"role": "assistant", "content": "맑습니다."}

        steps = connection.execute(
            "SELECT * FROM trace_steps WHERE trace_id = ? ORDER BY step_index",
            (sample.trace_id,),
        ).fetchall()
        assert [step[3] for step in steps] == ["respond"]
        assert json.loads(steps[0][7]) == {"content": "맑습니다."}
        assert json.loads(steps[0][8]) == {}


def test_search_index_is_filled_by_the_trigger(tmp_path: Path) -> None:
    path = tmp_path / "traces.db"
    writer = TraceStoreWriter(path)
    writer.add(_sample("서울 날씨 알려 줘", "맑습니다."))
    writer.close()

    with closing(sqlite3.connect(path)) as connection:
        found = connection.execute(
            "SELECT query FROM traces_fts WHERE traces_fts MATCH ?", ("날씨",)
        ).fetchall()
        assert found == [("서울 날씨 알려 줘",)]


def test_existing_file_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "traces.db"
    first = TraceStoreWriter(path)
    first.add(_sample("하나", "답 하나"))
    first.close()

    second = TraceStoreWriter(path)
    second.add(_sample("둘", "답 둘"))
    second.close()

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT query FROM traces").fetchall() == [("둘",)]


def test_closing_without_commit_leaves_no_rows(tmp_path: Path) -> None:
    path = tmp_path / "traces.db"
    writer = TraceStoreWriter(path)
    writer.add(_sample("하나", "답 하나"))
    writer.close(commit=False)

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT count(*) FROM traces").fetchone() == (0,)


def test_same_sample_twice_is_an_error(tmp_path: Path) -> None:
    sample = _sample("하나", "답 하나")
    writer = TraceStoreWriter(tmp_path / "traces.db")
    writer.add(sample)

    with pytest.raises(TraceStoreError):
        writer.add(sample)
    writer.close(commit=False)


def test_unwritable_place_is_reported(tmp_path: Path) -> None:
    with pytest.raises(TraceStoreError):
        TraceStoreWriter(tmp_path / "no-such-folder" / "traces.db")
