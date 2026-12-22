/**
 * @file ApprovalInline.tsx
 * @description 대화 판 안의 승인 카드 — 글로 시킨 일의 승인 요청을 입력 칸 바로 위에 보여, 오른쪽 위의 승인 판을 못 봐도 그 자리에서 승인하거나 거부합니다.
 * @module features/approval/components/approval-inline/ApprovalInline
 *
 * 오른쪽 위의 승인 판과 같은 요청을 줄여서 보입니다. 말이나 예약으로 온 요청은 여기에 보이지 않습니다.
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { formatRemaining, remainingSeconds } from "@/features/approval/lib/approvalView";
import type { Approval, ApprovalDecision, PendingApprovals } from "@/features/approval/types/approval";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ApprovalInline.module.css";

/** 되돌릴 수 없는 변경의 등급. 이 등급은 위험 색으로 보입니다. */
const IRREVERSIBLE_GRADE = 3;

type ApprovalInlineProps = {
  /** 대답을 기다리는 요청과 서버와의 시계 차이 */
  pending: PendingApprovals;
  /** 지금 이 화면의 시각(ms) */
  nowMs: number;
  /** 답을 보내고 있는 요청의 번호 */
  busyId: string | null;
  /** 화면에 알릴 오류의 코드 */
  noticeCode: string | null;
  /** 요청에 승인이나 거부로 답합니다. */
  onDecide: (approvalId: string, decision: ApprovalDecision) => void;
};

/**
 * 글로 시킨 일 가운데 가장 먼저 온 승인 요청을 줄여서 그립니다. 그런 요청이 없으면 아무것도 그리지 않습니다.
 * @param {ApprovalInlineProps} props - 기다리는 요청, 지금 시각, 상태, 답하는 함수
 * @returns {ReactNode} 대화 판 안의 승인 카드
 */
export function ApprovalInline({
  pending,
  nowMs,
  busyId,
  noticeCode,
  onDecide,
}: ApprovalInlineProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.approval;

  const request: Approval | undefined = pending.items.find(
    (item) => item.requestChannel === "screen",
  );
  if (request === undefined) {
    return null;
  }

  // 보일 값을 미리 정합니다.
  const isIrreversible = request.grade === IRREVERSIBLE_GRADE;
  const gradeTag = isIrreversible ? labels.gradeTags.irreversible : labels.gradeTags.reversible;
  const seconds = remainingSeconds(request.expiresAtMs, nowMs, pending.clockOffsetMs);
  const remaining = t("approval.remaining", { time: formatRemaining(seconds) });
  const isBusy = busyId === request.id;
  const cardClass = isIrreversible ? `${styles.card} ${styles.irreversible}` : styles.card;
  const approveClass = isIrreversible
    ? `${styles.button} ${styles.danger}`
    : `${styles.button} ${styles.primary}`;

  return (
    <section className={cardClass} aria-label={labels.inline.label} aria-live="polite">
      <div className={styles.header}>
        <span className={styles.tag}>{gradeTag}</span>
        <span className={styles.remaining} role="timer" aria-live="off">
          {remaining}
        </span>
      </div>
      <p className={styles.title}>{request.title}</p>
      {request.target !== null && <p className={styles.target}>{request.target}</p>}
      {request.detail !== null && <p className={styles.detail}>{request.detail}</p>}
      <p className={styles.hint}>{labels.inline.hint}</p>
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(labels.notices, noticeCode, labels.notices.fallback)}
        </p>
      )}
      <div className={styles.actions}>
        <button
          type="button"
          className={approveClass}
          disabled={isBusy}
          onClick={() => onDecide(request.id, "approve")}
        >
          {labels.approve}
        </button>
        <button
          type="button"
          className={styles.button}
          disabled={isBusy}
          onClick={() => onDecide(request.id, "deny")}
        >
          {labels.deny}
        </button>
      </div>
    </section>
  );
}
