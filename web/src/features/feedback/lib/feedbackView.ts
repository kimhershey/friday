/**
 * @file feedbackView.ts
 * @description 피드백을 화면에 보일 모습으로 바꾸는 계산입니다.
 * @module features/feedback/lib/feedbackView
 */

import {
  REASON_TAGS,
  type AnswerFeedback,
  type FeedbackDraft,
  type FeedbackMark,
  type ReasonTag,
} from "@/features/feedback/types/feedback";

const SCORE_GOOD = 1;
const SCORE_BAD = 0;

/**
 * 피드백이 화면에서 어떤 모습인지 정합니다.
 * @param {AnswerFeedback | null} feedback - 답에 남아 있는 피드백
 * @returns {FeedbackMark | null} 좋음, 나쁨, 고친 답, 그 밖의 점수. 남긴 것이 없으면 null
 */
export function markOf(feedback: AnswerFeedback | null): FeedbackMark | null {
  if (feedback === null) {
    return null;
  }
  if (feedback.kind === "correction") {
    return "corrected";
  }
  if (feedback.score === SCORE_GOOD) {
    return "good";
  }
  if (feedback.score === SCORE_BAD) {
    return "bad";
  }
  return "scored";
}

/**
 * 이유를 붙일 수 있는 피드백인지 봅니다. 나쁜 답과 고친 답에만 붙입니다.
 * @param {FeedbackMark | null} mark - 피드백의 모습
 * @returns {boolean} 이유를 붙일 수 있으면 true
 */
export function canTakeReasons(mark: FeedbackMark | null): boolean {
  return mark === "bad" || mark === "corrected";
}

/**
 * 이유 하나를 붙이거나 뗀 목록을 만듭니다. 순서는 화면의 순서를 따릅니다.
 * @param {readonly ReasonTag[]} tags - 지금 붙어 있는 이유
 * @param {ReasonTag} tag - 붙이거나 뗄 이유
 * @returns {ReasonTag[]} 바뀐 목록
 */
export function toggleReason(tags: readonly ReasonTag[], tag: ReasonTag): ReasonTag[] {
  const isOn = tags.includes(tag);
  return REASON_TAGS.filter((item) => {
    if (item === tag) {
      return !isOn;
    }
    return tags.includes(item);
  });
}

/**
 * 남아 있는 피드백을 이유만 바꿔 다시 남길 모양으로 만듭니다.
 * @param {AnswerFeedback} feedback - 답에 남아 있는 피드백
 * @param {readonly ReasonTag[]} reasonTags - 새 이유 목록
 * @returns {FeedbackDraft | null} 다시 남길 피드백. 이유를 붙일 수 없는 피드백이면 null
 */
export function withReasons(
  feedback: AnswerFeedback,
  reasonTags: readonly ReasonTag[],
): FeedbackDraft | null {
  const mark = markOf(feedback);
  if (mark === "corrected" && feedback.correctedText !== null) {
    return {
      correctedText: feedback.correctedText,
      reasonTags,
      correctedToolCall: feedback.correctedToolCall,
    };
  }
  if (mark === "bad") {
    return { rating: "bad", reasonTags };
  }
  return null;
}

/**
 * 피드백을 답의 번호로 찾을 수 있게 모읍니다.
 * @param {readonly AnswerFeedback[]} items - 대화의 피드백
 * @returns {Map<string, AnswerFeedback>} 답의 번호와 피드백
 */
export function indexByMessage(items: readonly AnswerFeedback[]): Map<string, AnswerFeedback> {
  return new Map(items.map((item) => [item.messageId, item]));
}
