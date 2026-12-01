/**
 * @file PendingCards.tsx
 * @description 승인과 권한 창의 기다리는 요청 탭 — 요청마다 카드로 보이고, 승인이나 거부로 답합니다(시안 WPerms).
 * @module features/approval/components/pending-cards/PendingCards
 */

"use client";

import type { ReactNode } from "react";

import {
  approvalSummary,
  formatRemaining,
  remainingSeconds,
} from "@/features/approval/lib/approvalView";
import type {
  Approval,
  ApprovalDecision,
  PendingApprovals,
} from "@/features/approval/types/approval";
import { useLocale } from "@/i18n/useLocale";

import styles from "./PendingCards.module.css";

/** 되돌릴 수 없는 변경의 등급. 이 등급은 위험 색으로 보입니다. */
const IRREVERSIBLE_GRADE = 3;

type PendingCardsProps = {
  /** 대답을 기다리는 요청과 서버와의 시계 차이 */
  pending: PendingApprovals;
  /** 지금 이 화면의 시각(ms) */
  nowMs: number;
  /** 답을 보내고 있는 요청의 번호 */
  busyId: string | null;
  /** 요청에 승인이나 거부로 답합니다. */
  onDecide: (approvalId: string, decision: ApprovalDecision) => void;
};

/**
 * 기다리는 요청을 카드로 그립니다. 없으면 없다고 알립니다.
 * @param {PendingCardsProps} props - 기다리는 요청, 지금 시각, 상태, 답하는 함수
 * @returns {ReactNode} 카드 목록과 안내
 */
export function PendingCards({ pending, nowMs, busyId, onDecide }: PendingCardsProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.approval;

  if (pending.items.length === 0) {
    return <p className={styles.empty}>{labels.window.pending.empty}</p>;
  }

  /** 요청 하나의 카드를 그립니다. */
  const renderCard = (request: Approval): ReactNode => {
    const isIrreversible = request.grade === IRREVERSIBLE_GRADE;
    const gradeTag = isIrreversible ? labels.gradeTags.irreversible : labels.gradeTags.reversible;
    const seconds = remainingSeconds(request.expiresAtMs, nowMs, pending.clockOffsetMs);
    const summary = approvalSummary(request);
    const cardClass = isIrreversible ? `${styles.card} ${styles.irreversible}` : styles.card;
    const approveClass = isIrreversible ? `${styles.button} ${styles.danger}` : `${styles.button} ${styles.primary}`;
    const isBusy = busyId === request.id;

    return (
      <li key={request.id} className={cardClass}>
        <div className={styles.header}>
          <span className={styles.tag}>{gradeTag}</span>
          <span className={styles.remaining}>
            {t("approval.remaining", { time: formatRemaining(seconds) })}
          </span>
        </div>
        <h3 className={styles.title}>{request.title}</h3>
        {request.detail !== null && <p className={styles.detail}>{request.detail}</p>}
        {summary !== null && <p className={styles.summary}>{summary}</p>}
        {request.gradeReason !== null && <p className={styles.summary}>{request.gradeReason}</p>}
        {request.requestChannel === "voice" && (
          <p className={styles.voiceHint}>{labels.window.pending.voiceHint}</p>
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
      </li>
    );
  };

  return (
    <>
      <ul className={styles.list}>{pending.items.map(renderCard)}</ul>
      <p className={styles.note}>{labels.window.pending.note}</p>
    </>
  );
}
