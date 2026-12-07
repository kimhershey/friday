/**
 * @file AnswerFeedback.tsx
 * @description 답 아래의 평가 줄 — 좋음, 나쁨, 고쳐 쓰기 단추와 나쁜 이유, 고친 답을 보입니다(TR-08, TR-09).
 * @module features/feedback/components/answer-feedback/AnswerFeedback
 */

"use client";

import { useState, type ReactNode } from "react";

import { CorrectionForm } from "@/features/feedback/components/answer-feedback/CorrectionForm";
import { formatToolArguments } from "@/features/feedback/lib/correctedTool";
import { canTakeReasons, markOf } from "@/features/feedback/lib/feedbackView";
import {
  NO_TOOL_NAME,
  REASON_TAGS,
  type AnswerFeedback as AnswerFeedbackValue,
  type FeedbackActions,
} from "@/features/feedback/types/feedback";
import { useLocale } from "@/i18n/useLocale";

import styles from "./AnswerFeedback.module.css";

type AnswerFeedbackProps = {
  /** 평가할 답 */
  answer: { messageId: string; text: string };
  /** 이 답에 지금 남아 있는 피드백. 없으면 null */
  feedback: AnswerFeedbackValue | null;
  actions: FeedbackActions;
};

/** 엄지 그림의 선. 아래로 뒤집어 나쁨에도 씁니다. */
const THUMB_PATH =
  "M7 11v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3Zm0 0 4-8a2.5 2.5 0 0 1 2.5 2.5V9h4.6a2 2 0 0 1 2 2.4l-1.3 7a2 2 0 0 1-2 1.6H7";

const PENCIL_PATH = "M4 20h4L19 9l-4-4L4 16v4Zm9.5-13.5 4 4";

/**
 * 단추 안의 선 그림을 그립니다. 뜻은 단추의 이름이 전하므로 그림은 읽어 주지 않습니다.
 * @param {{ path: string; isFlipped?: boolean }} props - 선의 모양과, 위아래로 뒤집을지
 * @returns {ReactNode} 선 그림
 */
function LineIcon({ path, isFlipped = false }: { path: string; isFlipped?: boolean }): ReactNode {
  return (
    <svg
      className={isFlipped ? styles.flipped : undefined}
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={path} />
    </svg>
  );
}

/**
 * 답 하나의 평가 줄을 그립니다.
 * @param {AnswerFeedbackProps} props - 답, 남아 있는 피드백, 동작
 * @returns {ReactNode} 평가 단추, 이유, 고친 답
 */
export function AnswerFeedback({ answer, feedback, actions }: AnswerFeedbackProps): ReactNode {
  const { strings } = useLocale();
  const [isEditing, setIsEditing] = useState(false);
  const labels = strings.feedback.answer;
  const mark = markOf(feedback);
  const correctedText = feedback?.correctedText ?? null;
  const correctedToolCall = feedback?.correctedToolCall ?? null;
  const reasonTags = feedback?.reasonTags ?? [];
  const showsReasons = canTakeReasons(mark);
  const showsCorrected = correctedText !== null && !isEditing;

  return (
    <div className={styles.block}>
      <div className={styles.buttons} role="group" aria-label={labels.group}>
        <button
          type="button"
          className={styles.iconButton}
          aria-label={labels.good}
          title={labels.good}
          aria-pressed={mark === "good"}
          onClick={() => void actions.rate(answer.messageId, "good")}
        >
          <LineIcon path={THUMB_PATH} />
        </button>
        <button
          type="button"
          className={styles.iconButton}
          aria-label={labels.bad}
          title={labels.bad}
          aria-pressed={mark === "bad"}
          onClick={() => void actions.rate(answer.messageId, "bad")}
        >
          <LineIcon path={THUMB_PATH} isFlipped />
        </button>
        <button
          type="button"
          className={styles.iconButton}
          aria-label={labels.correct}
          title={labels.correct}
          aria-pressed={mark === "corrected"}
          aria-expanded={isEditing}
          onClick={() => setIsEditing((previous) => !previous)}
        >
          <LineIcon path={PENCIL_PATH} />
        </button>
      </div>

      {showsReasons && (
        <ul className={styles.reasons} aria-label={labels.reasons}>
          {REASON_TAGS.map((tag) => (
            <li key={tag}>
              <button
                type="button"
                className={styles.chip}
                aria-pressed={reasonTags.includes(tag)}
                onClick={() => void actions.toggleReason(answer.messageId, tag)}
              >
                {strings.feedback.reasons[tag]}
              </button>
            </li>
          ))}
        </ul>
      )}

      {showsCorrected && (
        <div className={styles.corrected}>
          <div className={styles.correctedCaption}>{labels.correctedCaption}</div>
          <div className={styles.correctedText}>{correctedText}</div>
          {correctedToolCall !== null && (
            <>
              <div className={styles.correctedCaption}>{labels.correctedToolCaption}</div>
              {correctedToolCall.name === NO_TOOL_NAME && (
                <div className={styles.correctedText}>{labels.correctedToolNone}</div>
              )}
              {correctedToolCall.name !== NO_TOOL_NAME && (
                <div className={`${styles.correctedText} ${styles.code}`}>
                  {`${correctedToolCall.name} ${formatToolArguments(correctedToolCall)}`.trim()}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {isEditing && (
        <CorrectionForm
          initialText={correctedText ?? answer.text}
          hasCorrection={correctedText !== null}
          initialToolCall={correctedToolCall}
          onSave={(text, toolCall) => actions.correct(answer.messageId, text, toolCall)}
          onRemove={() => actions.withdraw(answer.messageId)}
          onClose={() => setIsEditing(false)}
        />
      )}
    </div>
  );
}
