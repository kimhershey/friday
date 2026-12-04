"""
@file datasets.py
@description 공용 낱말(CMN) — 학습 데이터 묶음(내보내기)의 상태, 작업 단계, 파일 이름입니다(TR-01, TR-06).
@module shared.domain.datasets

백엔드(묶음 목록과 만들기 요청)와 작업 실행기(묶음을 만드는 처리기)가 같은 이름을 씁니다.
"""

from enum import StrEnum


class DatasetExportStatus(StrEnum):
    """묶음의 상태."""

    BUILDING = "building"  # 만드는 중
    READY = "ready"  # 다 만들어 쓸 수 있음
    FAILED = "failed"  # 만들다 실패하거나 멈춤


class DatasetExportStep(StrEnum):
    """묶음 만들기 작업의 단계."""

    COLLECT = "collect"  # 확정한 표본을 읽고 개인정보를 가림
    WRITE = "write"  # 파일을 만들어 Data Storage에 둠
    RECORD = "record"  # 목록에 표본 수와 체크섬을 적음


DATASET_EXPORT_STEPS: tuple[DatasetExportStep, ...] = tuple(DatasetExportStep)

# 작업의 값에서 묶음 번호를 담는 이름
EXPORT_ID_PAYLOAD_KEY = "export_id"

# 묶음에 드는 파일의 이름
TRACE_STORE_FILE = "traces.db"  # OpenJarvis의 기록 저장소 파일(SQLite)
SFT_PAIRS_FILE = "sft_pairs.jsonl"  # 입력과 출력의 쌍
CONVERSATIONS_FILE = "conversations.jsonl"  # 대화 전체 형식(system, 도구 호출 과정 포함)
MANIFEST_FILE = "manifest.json"  # 추출 기준, 표본 수, 파일별 체크섬
DATASET_DATA_FILES: tuple[str, ...] = (TRACE_STORE_FILE, SFT_PAIRS_FILE, CONVERSATIONS_FILE)

# 파일의 형식을 맞춘 OpenJarvis의 버전
EXPORT_FORMAT = "openjarvis-1.0.4"
