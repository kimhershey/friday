/**
 * @file sample.ts
 * @description 학습 표본과 학습 데이터 창(FW-08)의 타입입니다(TR-11). 낱말은 백엔드와 같습니다.
 * @module features/feedback/types/sample
 */

import type {
  CorrectedToolCall,
  FeedbackKind,
  ReasonTag,
} from "@/features/feedback/types/feedback";

/** 표본의 상태: 후보, 확정, 제외, 평가 문항. */
export const SAMPLE_STATUSES = ["candidate", "confirmed", "excluded", "eval"] as const;

export type SampleStatus = (typeof SAMPLE_STATUSES)[number];

/** 표본을 학습 묶음에서 뺀 까닭: 직접 뺌, 같은 쌍이 이미 있음. */
export const EXCLUSION_REASONS = ["user", "duplicate"] as const;

export type ExclusionReason = (typeof EXCLUSION_REASONS)[number];

/** 점수를 누가 매겼는지: 사용자의 평가, 사용자의 점수, 자동 신호, 채점 모델. */
export const SCORE_ORIGINS = ["user_rating", "user_score", "auto_signal", "judge"] as const;

export type ScoreOrigin = (typeof SCORE_ORIGINS)[number];

/** 점수가 사용자가 직접 남긴 것인 출처. */
export const USER_ORIGINS: readonly ScoreOrigin[] = ["user_rating", "user_score"];

/**
 * 턴에서 읽은 자동 신호(TR-10): 다시 물음, 끼어들어 고쳐 말함, 승인 거부, 형식 오류,
 * 다시 묻지 않음, 작업 완료, 채점 모델이 점수를 내지 못함.
 */
export const AUTO_SIGNALS = [
  "reasked",
  "interrupted",
  "approval_denied",
  "format_error",
  "not_reasked",
  "task_done",
  "judge_unreadable",
] as const;

export type AutoSignal = (typeof AUTO_SIGNALS)[number];

/** 학습 데이터 창의 표본 탭. 놓인 순서가 화면의 순서입니다. */
export const SAMPLE_TABS = ["candidate", "confirmed", "excluded"] as const;

export type SampleTab = (typeof SAMPLE_TABS)[number];

/** 학습 데이터 창의 탭 전부: 표본 탭 셋과 내보내기. */
export const DATA_TABS = [...SAMPLE_TABS, "export"] as const;

export type DataTab = (typeof DATA_TABS)[number];

/** 학습 표본 하나. */
export type TrainingSample = {
  id: string;
  status: SampleStatus;
  /** 표본의 점수(0~1). 고친 답이 있으면 1 */
  score: number;
  origin: ScoreOrigin;
  kind: FeedbackKind;
  /** 사용자가 한 말 */
  question: string;
  /** 프라이데이가 한 원래의 답 */
  answer: string;
  /** 고친 답. 없으면 null */
  correctedText: string | null;
  /** 고친 답과 함께 남긴 올바른 도구 호출(TR-09). 없으면 null */
  correctedToolCall: CorrectedToolCall | null;
  reasonTags: ReasonTag[];
  /** 밖에서 읽은 글이 든 턴이라 확인이 필요한지 */
  needsReview: boolean;
  /** 고친 답을 적지 않고도 확정할 수 있는지 */
  canConfirm: boolean;
  /** 제외한 까닭. 제외하지 않았으면 null */
  exclusionReason: ExclusionReason | null;
  /** 턴에서 읽은 자동 신호. 자동 점수를 매긴 적이 없으면 비어 있습니다. */
  signals: AutoSignal[];
  /** 자동 점수(0~1). 매긴 적이 없으면 null */
  autoScore: number | null;
  /** 자동 점수를 누가 매겼는지(자동 신호, 채점 모델). 매긴 적이 없으면 null */
  autoOrigin: ScoreOrigin | null;
  /** 채점 모델이 적은 이유. 없으면 null */
  judgeReason: string | null;
  /** 답한 시각(ISO 8601) */
  answeredAt: string;
  /** 표본이 마지막으로 바뀐 시각(ISO 8601) */
  updatedAt: string;
};

/** 상태마다 표본의 수. */
export type SampleCounts = Record<SampleStatus, number>;

/** 탭 하나의 표본과 상태마다의 수. */
export type SampleBoard = {
  items: TrainingSample[];
  counts: SampleCounts;
};

/** 학습 데이터 창의 스위치: 대화와 피드백을 모을지, 평가가 없는 답을 채점 모델로 채점할지. */
export type FeedbackSwitches = {
  isCollecting: boolean;
  usesJudge: boolean;
};

/** 검토 화면에서 표본에 내리는 결정. 고친 답은 확정하거나 평가 문항으로 보낼 때만 적습니다. */
export type SampleDecision = {
  status: SampleStatus;
  correctedText?: string;
};

/** 화면에 적는 평가의 모습: 좋음, 나쁨, 직접 준 점수, 고친 답, 자동 신호, 채점 모델. */
export type SampleRatingMark = "good" | "bad" | "scored" | "corrected" | "auto" | "judge";

/** 점수의 색: 높음, 가운데, 낮음. */
export type ScoreTone = "high" | "middle" | "low";

/** 표본에 결정을 내리는 동작. 받아들여졌으면 true */
export type DecideSample = (sampleId: string, decision: SampleDecision) => Promise<boolean>;
