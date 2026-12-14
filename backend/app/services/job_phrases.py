"""
@file job_phrases.py
@description service 계층(SVC-JOB) — 오래 걸리는 작업이 끝났을 때 하는 말입니다(AG-06, VR-12).
@module backend.app.services.job_phrases

모델을 쓰지 않고 정해 둔 글로 말합니다. 미리 소리로 만들어 두므로 음성 합성 서버가 내려가 있어도
나갑니다(VR-02).

사용자가 시킨 작업은 잘 끝났을 때와 실패했을 때 모두 알립니다. 스스로 도는 작업은 조용히 돌되,
백업은 실패했을 때만 알립니다(데이터를 지키는 일이므로). 취소한 작업은 사용자가 이미 알고 있어 알리지 않습니다.
"""

from collections.abc import Mapping

from shared.domain.backup import REQUESTED_BY_USER_PAYLOAD_KEY
from shared.domain.jobs import JobKind, JobStatus

NOTICE_IMPORT_DONE = "모델 가져오기가 끝났습니다. 모델 창에서 볼 수 있습니다."
NOTICE_IMPORT_FAILED = "모델 가져오기에 실패했습니다. 작업 창에서 까닭을 볼 수 있습니다."
NOTICE_EXPORT_DONE = "학습 데이터 묶음을 다 만들었습니다."
NOTICE_EXPORT_FAILED = "학습 데이터 묶음을 만들지 못했습니다. 작업 창에서 까닭을 볼 수 있습니다."
NOTICE_EVAL_DONE = "모델 평가가 끝났습니다. 모델 창에서 결과를 볼 수 있습니다."
NOTICE_EVAL_FAILED = "모델 평가를 끝내지 못했습니다. 작업 창에서 까닭을 볼 수 있습니다."
NOTICE_BACKUP_DONE = "백업을 마쳤습니다."
NOTICE_BACKUP_FAILED = "백업에 실패했습니다. 작업 창에서 까닭을 볼 수 있습니다."

_DONE_BY_KIND: dict[JobKind, str] = {
    JobKind.MODEL_IMPORT: NOTICE_IMPORT_DONE,
    JobKind.DATASET_EXPORT: NOTICE_EXPORT_DONE,
    JobKind.MODEL_EVAL: NOTICE_EVAL_DONE,
    JobKind.BACKUP: NOTICE_BACKUP_DONE,
}
_FAILED_BY_KIND: dict[JobKind, str] = {
    JobKind.MODEL_IMPORT: NOTICE_IMPORT_FAILED,
    JobKind.DATASET_EXPORT: NOTICE_EXPORT_FAILED,
    JobKind.MODEL_EVAL: NOTICE_EVAL_FAILED,
    JobKind.BACKUP: NOTICE_BACKUP_FAILED,
}
# 승인 내용처럼 사용자에게 보이는 글에 쓰는 작업의 이름.
_TITLE_BY_KIND: dict[JobKind, str] = {
    JobKind.MODEL_IMPORT: "모델 가져오기",
    JobKind.DATASET_EXPORT: "학습 데이터 묶음 만들기",
    JobKind.MODEL_EVAL: "모델 평가",
    JobKind.AUTO_SCORE: "자동 점수 매기기",
    JobKind.BACKUP: "백업",
}
# 미리 소리로 만들어 두는 안내(VR-02).
FIXED_NOTICES: tuple[str, ...] = (*_DONE_BY_KIND.values(), *_FAILED_BY_KIND.values())


def job_title(kind: JobKind) -> str:
    """
    작업의 종류를 사용자에게 보이는 이름으로 옮깁니다.

    @param kind: 작업의 종류
    @returns: 이름. 이름을 정해 두지 않은 종류면 종류의 값 그대로
    """
    return _TITLE_BY_KIND.get(kind, kind.value)


def finished_notice(kind: JobKind, status: JobStatus, payload: Mapping[str, object]) -> str | None:
    """
    끝난 작업을 알리는 말을 고릅니다.

    @param kind: 작업의 종류
    @param status: 끝난 상태
    @param payload: 작업에 넘긴 값. 백업을 사용자가 시켰는지 봅니다.
    @returns: 말할 글. 알리지 않는 작업이면 None
    """
    if status is JobStatus.FAILED:
        return _FAILED_BY_KIND.get(kind)
    if status is not JobStatus.SUCCEEDED:
        return None
    # 주기에 따라 스스로 돈 백업은 잘 끝났으면 조용히 둡니다.
    is_own_backup = (
        kind is JobKind.BACKUP and payload.get(REQUESTED_BY_USER_PAYLOAD_KEY) is not True
    )
    if is_own_backup:
        return None
    return _DONE_BY_KIND.get(kind)
