"""
@file trace_store.py
@description 학습 데이터 묶음 만들기(SCH-JOBS) — OpenJarvis의 기록 저장소 파일(SQLite)을 같은 모양으로 만듭니다(TR-06).
@module scheduler.jobs.dataset_export.trace_store

테이블과 열, 검색 색인과 그 트리거는 OpenJarvis 1.0.4의 `traces/store.py`가 만드는 것과 같습니다.
그래야 학습 환경의 OpenJarvis가 이 파일을 수정 없이 엽니다. OpenJarvis 패키지는 쓰지 않습니다.
파일 하나로 옮길 수 있게 WAL 방식은 켜지 않습니다(OpenJarvis가 열 때 스스로 켭니다).
"""

import json
import sqlite3
from pathlib import Path

from scheduler.jobs.dataset_export.bundle import BundleSample, trace_values

_CREATE_TRACES = """\
CREATE TABLE IF NOT EXISTS traces (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id             TEXT    NOT NULL UNIQUE,
    query                TEXT    NOT NULL DEFAULT '',
    agent                TEXT    NOT NULL DEFAULT '',
    model                TEXT    NOT NULL DEFAULT '',
    engine               TEXT    NOT NULL DEFAULT '',
    result               TEXT    NOT NULL DEFAULT '',
    outcome              TEXT,
    feedback             REAL,
    started_at           REAL    NOT NULL DEFAULT 0.0,
    ended_at             REAL    NOT NULL DEFAULT 0.0,
    total_tokens         INTEGER NOT NULL DEFAULT 0,
    total_latency_seconds REAL   NOT NULL DEFAULT 0.0,
    metadata             TEXT    NOT NULL DEFAULT '{}',
    messages             TEXT    NOT NULL DEFAULT '[]'
);
"""

_CREATE_STEPS = """\
CREATE TABLE IF NOT EXISTS trace_steps (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id         TEXT    NOT NULL,
    step_index       INTEGER NOT NULL,
    step_type        TEXT    NOT NULL,
    timestamp        REAL    NOT NULL DEFAULT 0.0,
    duration_seconds REAL    NOT NULL DEFAULT 0.0,
    input            TEXT    NOT NULL DEFAULT '{}',
    output           TEXT    NOT NULL DEFAULT '{}',
    metadata         TEXT    NOT NULL DEFAULT '{}',
    FOREIGN KEY (trace_id) REFERENCES traces(trace_id)
);
"""

_CREATE_FTS = """\
CREATE VIRTUAL TABLE IF NOT EXISTS traces_fts USING fts5(
    trace_id, query, result, agent,
    content='traces',
    content_rowid='rowid',
    tokenize='unicode61'
);
"""

_FTS_SYNC_INSERT = """\
CREATE TRIGGER IF NOT EXISTS traces_fts_ai AFTER INSERT ON traces BEGIN
    INSERT INTO traces_fts(rowid, trace_id, query, result, agent)
    VALUES (new.rowid, new.trace_id, new.query, new.result, new.agent);
END;
"""

_INSERT_TRACE = """\
INSERT INTO traces (
    trace_id, query, agent, model, engine, result,
    outcome, feedback, started_at, ended_at,
    total_tokens, total_latency_seconds, metadata, messages
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_INSERT_STEP = """\
INSERT INTO trace_steps (
    trace_id, step_index, step_type, timestamp,
    duration_seconds, input, output, metadata
) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""


class TraceStoreError(Exception):
    """기록 저장소 파일을 만들지 못했을 때의 오류."""


class TraceStoreWriter:
    """
    OpenJarvis의 기록 저장소 파일을 만드는 쓰개. 표본을 받는 대로 적고, 닫을 때 한꺼번에 확정합니다.

    @param path: 만들 파일의 자리(작업용 임시 폴더 안). 같은 자리에 파일이 있으면 새로 만듭니다.
    @raises TraceStoreError: SQLite가 파일을 만들지 못했을 때(검색 색인 기능이 없는 경우 포함)
    """

    def __init__(self, path: Path) -> None:
        path.unlink(missing_ok=True)
        self.count = 0
        try:
            # 작업 실행기는 막히는 일을 다른 스레드에 맡기므로, 연 스레드가 아니어도 쓸 수 있게 합니다.
            self._connection = sqlite3.connect(path, check_same_thread=False)
            self._connection.execute(_CREATE_TRACES)
            self._connection.execute(_CREATE_STEPS)
            self._connection.execute(_CREATE_FTS)
            self._connection.execute(_FTS_SYNC_INSERT)
        except sqlite3.Error as error:
            raise TraceStoreError("기록 저장소 파일을 만들지 못했습니다") from error

    def add(self, sample: BundleSample) -> None:
        """
        표본 하나를 실행 기록 한 줄과 그 단계들로 적습니다.

        @raises TraceStoreError: 적지 못했을 때
        """
        steps = [
            (
                sample.trace_id,
                index,
                step.step_type,
                step.timestamp,
                step.duration_seconds,
                json.dumps(step.input, ensure_ascii=False),
                json.dumps(step.output, ensure_ascii=False),
                "{}",
            )
            for index, step in enumerate(sample.steps)
        ]
        try:
            self._connection.execute(_INSERT_TRACE, trace_values(sample))
            self._connection.executemany(_INSERT_STEP, steps)
        except sqlite3.Error as error:
            raise TraceStoreError("실행 기록을 적지 못했습니다") from error
        self.count += 1

    def close(self, *, commit: bool = True) -> None:
        """
        파일을 닫습니다.

        @param commit: 적은 것을 확정할지. 중간에 그만둘 때는 False
        @raises TraceStoreError: 확정하지 못했을 때
        """
        try:
            if commit:
                self._connection.commit()
        except sqlite3.Error as error:
            raise TraceStoreError("기록 저장소 파일을 확정하지 못했습니다") from error
        finally:
            self._connection.close()
