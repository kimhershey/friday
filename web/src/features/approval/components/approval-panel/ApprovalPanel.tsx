/**
 * @file ApprovalPanel.tsx
 * @description 승인 판(HD-05) — 대답을 기다리는 승인 요청을 보이고, 화면에서 승인이나 거부로 답합니다.
 * @module features/approval/components/approval-panel/ApprovalPanel
 *
 * 가장 먼저 온 요청 하나를 크게 보이고, 더 있으면 건수를 알립니다. 남은 시간이 지나면 백엔드가 취소합니다.
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { formatRemaining, formatRequestTime, remainingSeconds } from "@/features/approval/lib/approvalView";
import type {
  Approval,
  ApprovalDecision,
  PendingApprovals,
} from "@/features/approval/types/approval";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ApprovalPanel.module.css";

/** 되돌릴 수 없는 변경의 등급. 이 등급은 위험 색으로 보입니다. */
const IRREVERSIBLE_GRADE = 3;

type ApprovalPanelProps = {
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

type DetailRowProps = {
  label: string;
  children: ReactNode;
};

/**
 * 이름과 값이 나란한 줄 하나를 그립니다.
 * @param {DetailRowProps} props - 이름과 값
 * @returns {ReactNode} 줄
 */
function DetailRow({ label, children }: DetailRowProps): ReactNode {
  return (
    <div className={styles.row}>
      <dt className={styles.rowLabel}>{label}</dt>
      <dd className={styles.rowValue}>{children}</dd>
    </div>
  );
}

/**
 * 승인 판을 그립니다. 기다리는 요청이 없으면 아무것도 그리지 않습니다.
 * @param {ApprovalPanelProps} props - 기다리는 요청, 지금 시각, 상태, 답하는 함수
 * @returns {ReactNode} 승인 판
 */
export function ApprovalPanel({
  pending,
  nowMs,
  busyId,
  noticeCode,
  onDecide,
}: ApprovalPanelProps): ReactNode {
  const { locale, strings, t } = useLocale();
  const labels = strings.approval;

  const request: Approval | undefined = pending.items[0];
  if (request === undefined) {
    return null;
  }

  // 보일 값을 미리 정합니다.
  const isIrreversible = request.grade === IRREVERSIBLE_GRADE;
  const gradeTag = isIrreversible ? labels.gradeTags.irreversible : labels.gradeTags.reversible;
  const seconds = remainingSeconds(request.expiresAtMs, nowMs, pending.clockOffsetMs);
  const remaining = t("approval.remaining", { time: formatRemaining(seconds) });
  const requestCaption = t("approval.requestCaption", {
    time: formatRequestTime(request.createdAt, locale),
    channel: labels.channels[request.requestChannel],
  });
  // 말로 한 요청은 말로 대답할 수 있습니다. 그 밖의 요청은 화면에서 답합니다.
  const hint = request.requestChannel === "voice" ? labels.hints.voice : labels.hints.screen;
  const moreCount = pending.items.length - 1;
  const isBusy = busyId === request.id;
  const panelClass = isIrreversible ? `${styles.panel} ${styles.irreversible}` : styles.panel;
  const approveClass = isIrreversible ? `${styles.button} ${styles.danger}` : `${styles.button} ${styles.primary}`;

  return (
    <section className={panelClass} aria-label={labels.panelLabel} aria-live="polite" data-solid>
      <div className={styles.header}>
        <span className={styles.tag}>{gradeTag}</span>
        <span className={styles.remaining} role="timer" aria-live="off">
          {remaining}
        </span>
      </div>
      <h2 className={styles.title}>{request.title}</h2>

      <dl className={styles.rows}>
        {request.target !== null && <DetailRow label={labels.rows.target}>{request.target}</DetailRow>}
        {request.impact !== null && <DetailRow label={labels.rows.impact}>{request.impact}</DetailRow>}
        {request.gradeReason !== null && (
          <DetailRow label={labels.rows.grade}>{request.gradeReason}</DetailRow>
        )}
        <DetailRow label={labels.rows.request}>{requestCaption}</DetailRow>
      </dl>
      {request.detail !== null && <p className={styles.detail}>{request.detail}</p>}

      <p className={styles.hint}>{hint}</p>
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
      {moreCount > 0 && <p className={styles.more}>{t("approval.more", { count: moreCount })}</p>}
    </section>
  );
}
