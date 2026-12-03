/**
 * @file feedback.ts
 * @description 답의 평가와 고친 답(TR-08, TR-09)의 타입입니다. 낱말은 백엔드와 같습니다.
 * @module features/feedback/types/feedback
 */

/** 피드백의 종류: 평가, 고친 답. */
export const FEEDBACK_KINDS = ["rating", "correction"] as const;

export type FeedbackKind = (typeof FEEDBACK_KINDS)[number];

/** 나쁜 답이나 고친 답에 붙이는 이유. 놓인 순서가 화면의 순서입니다. */
export const REASON_TAGS = [
  "wrong_fact",
  "off_topic",
  "wrong_action",
  "wrong_tool",
  "too_long",
  "too_short",
  "awkward",
  "other",
] as const;

export type ReasonTag = (typeof REASON_TAGS)[number];

/** 고친 답의 최대 글자 수. 백엔드의 한도와 같습니다. */
export const MAX_CORRECTION_LENGTH = 8000;

/** 단추로 남기는 평가. */
export type FeedbackRating = "good" | "bad";

/** 답 하나에 지금 남아 있는 피드백. */
export type AnswerFeedback = {
  /** 평가한 답의 번호 */
  messageId: string;
  kind: FeedbackKind;
  /** 원래의 답에 매긴 점수(0~1) */
  score: number;
  /** 고친 답. 평가만 했으면 null */
  correctedText: string | null;
  reasonTags: ReasonTag[];
};

/** 대화 하나의 피드백. */
export type FeedbackBoard = {
  items: AnswerFeedback[];
  /** 피드백을 모으는 중인지(전체 설정). 꺼져 있으면 평가 단추를 감춥니다. */
  isCollecting: boolean;
  /** 이 대화를 모아도 되는지. false면 기록하지 않는 대화입니다(TR-13). */
  isRecorded: boolean;
};

/** 화면에 보이는 피드백의 모습: 좋음, 나쁨, 고친 답, 그 밖의 점수. */
export type FeedbackMark = "good" | "bad" | "corrected" | "scored";

/** 새로 남길 피드백: 평가이거나 고친 답. */
export type FeedbackDraft =
  | { rating: FeedbackRating; reasonTags: readonly ReasonTag[] }
  | { correctedText: string; reasonTags: readonly ReasonTag[] };

/** 답 하나에 할 수 있는 동작. */
export type FeedbackActions = {
  /** 좋음이나 나쁨을 남깁니다. 같은 평가가 이미 있으면 거둡니다. */
  rate: (messageId: string, rating: FeedbackRating) => Promise<void>;
  /** 고친 답을 남깁니다. 남겼으면 true */
  correct: (messageId: string, text: string) => Promise<boolean>;
  /** 남긴 평가나 고친 답을 거둡니다. */
  withdraw: (messageId: string) => Promise<void>;
  /** 이유 하나를 붙이거나 뗍니다. */
  toggleReason: (messageId: string, tag: ReasonTag) => Promise<void>;
};
