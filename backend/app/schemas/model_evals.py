"""
@file model_evals.py
@description 모델 관리(SVC-MODEL) — 학습 결과물의 평가, 교체 판정, 되돌리기 API의 응답 모양입니다(TR-04).
@module backend.app.schemas.model_evals

모델 창의 "학습 결과물" 탭(FW-01)이 쓰는 값입니다. 점수는 0~1의 비율로 보내고, 퍼센트와 문구는
웹이 만듭니다(UI-08). 평가에서 모델이 한 답은 내보내지 않습니다.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from shared.domain.evals import EvalRunStatus, ModelEvalStep, ReplaceBlocker


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class EvalSetView(_Schema):
    """
    평가 세트 하나의 결과.

    @param score: 통과한 비율(0~1)
    """

    set_id: str
    set_version: int
    total: int
    passed: int
    score: float


class EvalRunView(_Schema):
    """
    모델의 가장 나중 평가.

    @param score: 전체 점수(0~1). 끝난 평가에만 있습니다.
    @param step: 돌리는 중일 때의 단계. 차례를 기다리는 중이면 None
    @param progress: 돌리는 중일 때의 전체 진행 정도(0~1)
    @param cancel_requested: 멈추기를 요청해 둔 상태인지
    @param error_code: 실패한 까닭의 부호
    """

    id: uuid.UUID
    status: EvalRunStatus
    total: int
    passed: int
    score: float | None
    sets: list[EvalSetView]
    step: ModelEvalStep | None
    progress: float | None
    cancel_requested: bool
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None


class SetChangeView(_Schema):
    """세트 하나의 점수가 지금 모델에서 새 모델로 바뀐 양. delta가 음수면 내린 것입니다."""

    set_id: str
    before: float
    after: float
    delta: float


class ReplaceVerdictView(_Schema):
    """
    새 모델로 바꿔도 되는지의 판정.

    @param recommended: 교체를 제안하는지
    @param before: 지금 모델의 전체 점수(0~1)
    @param after: 새 모델의 전체 점수(0~1)
    @param gain: 오른 양. 내렸으면 음수
    @param worst_set: 가장 많이 내린(가장 적게 오른) 세트
    @param blockers: 제안하지 못하는 까닭
    """

    recommended: bool
    before: float
    after: float
    gain: float
    worst_set: SetChangeView | None
    blockers: list[ReplaceBlocker]


class EvalModelView(_Schema):
    """
    평가의 대상이 되는 모델 하나.

    @param dataset_version: 학습에 쓴 묶음의 버전(출처)
    @param tokens_per_second: 가져올 때 잰 초당 토큰 수. 잰 적이 없으면 None
    @param run: 가장 나중의 평가. 평가한 적이 없으면 None
    @param verdict: 지금 모델과 견준 판정. 두 모델의 평가가 모두 끝났을 때만 있습니다.
    """

    model_id: uuid.UUID
    name: str
    version: str
    base_model: str | None
    dataset_version: str | None
    tokens_per_second: float | None
    run: EvalRunView | None
    verdict: ReplaceVerdictView | None


class RollbackView(_Schema):
    """
    되돌리기를 누르면 일어날 일.

    @param available: 되돌릴 이전 모델이 있는지
    @param model_name: 되돌리면 다시 쓰게 될 모델의 이름
    """

    available: bool
    model_id: uuid.UUID | None
    model_name: str | None


class EvalCriteriaView(_Schema):
    """
    교체를 제안하는 기준. 화면이 숫자를 직접 적지 않도록 함께 보냅니다.

    @param min_gain: 전체 점수가 올라야 하는 양(0.02가 2%p)
    @param max_set_drop: 세트 하나에서 봐주는 하락(0.01이 1%p)
    @param min_tokens_per_second: 대답 속도의 기준
    """

    min_gain: float
    max_set_drop: float
    min_tokens_per_second: float


class EvalBoardView(_Schema):
    """
    "학습 결과물" 탭의 전체 값.

    @param baseline: 지금 대화에 쓰는 모델(일반 모드의 chat_main 자리). 자리가 비어 있으면 None
    @param candidates: 밖에서 학습해 가져온 모델들(새로 가져온 것부터)
    @param is_running: 돌리는 중인 평가가 있는지
    """

    baseline: EvalModelView | None
    candidates: list[EvalModelView]
    rollback: RollbackView
    criteria: EvalCriteriaView
    is_running: bool
