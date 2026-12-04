"""
@file jobs.py
@description 공용 낱말(CMN) — 작업 큐의 상태와 작업 종류의 이름입니다.
@module shared.domain.jobs
"""

from enum import StrEnum


class JobStatus(StrEnum):
    """작업의 상태."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


FINISHED_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
)


class JobKind(StrEnum):
    """작업의 종류. 작업 실행기의 처리기 등록부와 짝을 맞춥니다."""

    MODEL_IMPORT = "model_import"  # 모델 가져오기(EX-04)
    DATASET_EXPORT = "dataset_export"  # 학습 데이터 묶음 만들기(TR-06)
    MODEL_EVAL = "model_eval"  # 평가 세트로 모델 평가하기(TR-04)
    AUTO_SCORE = "auto_score"  # 평가가 없는 답에 자동으로 점수 매기기(TR-10)
    BACKUP = "backup"  # DB와 사용자가 만든 파일을 백업하기(NF-19)


class JobEventKind(StrEnum):
    """작업 진행 기록의 종류."""

    STEP = "step"
    LOG = "log"
    FINISHED = "finished"


class ModelImportStep(StrEnum):
    """모델 가져오기 작업의 단계(EX-04). 화면의 "검증 중 5 / 7"은 이 순서로 셉니다."""

    RECEIVE = "receive"  # 받기: 주소에서 내려받거나 올린 파일을 확인
    VERIFY_FILE = "verify_file"  # 확인: 체크섬, 형식, 양자화, 크기
    RECORD_LICENSE = "record_license"  # 라이선스 기록
    LINK_PROFILE = "link_profile"  # 프로필 연결(없으면 기본 프로필)
    TRIAL_LOAD = "trial_load"  # 시험 적재: 한국어 대화, 도구 호출, 입력 형태 점검
    MEASURE = "measure"  # 측정: GPU 메모리, 초당 토큰, 적재 시간
    REGISTER = "register"  # 등록: 사용 가능으로 바꾸고 알림


MODEL_IMPORT_STEPS: tuple[ModelImportStep, ...] = tuple(ModelImportStep)


def model_import_step_number(step: str | None) -> int:
    """
    가져오기 단계의 이름을 1부터 세는 순번으로 바꿉니다.

    @param step: 단계 이름. 아직 시작 전이면 None
    @returns 순번. 시작 전이거나 모르는 이름이면 0
    """
    for number, known in enumerate(MODEL_IMPORT_STEPS, start=1):
        if known.value == step:
            return number
    return 0
