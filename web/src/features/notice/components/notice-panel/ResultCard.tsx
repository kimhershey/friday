/**
 * @file ResultCard.tsx
 * @description 알림 판의 카드 하나 — 예약을 수행한 결과를 보이고, 닫을 때까지 둡니다(시안 Notice의 작업 결과).
 * @module features/notice/components/notice-panel/ResultCard
 */

"use client";

import type { ReactNode } from "react";

import { formatClock } from "@/features/notice/lib/noticeView";
import type { ResultItem } from "@/features/notice/types/notice";
import { useLocale } from "@/i18n/useLocale";

import styles from "./NoticePanel.module.css";

type ResultCardProps = {
  /** 예약을 수행한 결과 */
  item: ResultItem;
  /** 이 카드의 요청을 보내고 있는지 */
  isBusy: boolean;
  /** "닫기"를 눌렀을 때 */
  onClose: (runId: string) => void;
};

/**
 * 결과 하나의 카드를 그립니다.
 * @param {ResultCardProps} props - 결과, 상태, 닫는 동작
 * @returns {ReactNode} 카드
 */
export function ResultCard({ item, isBusy, onClose }: ResultCardProps): ReactNode {
  const { locale, strings, t } = useLocale();
  const labels = strings.notice.result;

  const isFailed = item.status === "failed";
  const statusClass = isFailed ? `${styles.status} ${styles.failed}` : styles.status;
  const statusText = t("notice.result.statusAt", {
    status: labels.statuses[item.status],
    time: formatClock(item.finishedAt, locale),
  });

  return (
    <section className={styles.card} aria-label={labels.label} data-solid>
      <div className={styles.header}>
        <span className={styles.label}>{labels.label}</span>
        <span className={statusClass}>{statusText}</span>
      </div>
      <h2 className={styles.title}>{item.title}</h2>
      <p className={styles.summary}>{item.summary}</p>
      <div className={styles.actions}>
        <button
          type="button"
          className={styles.button}
          disabled={isBusy}
          onClick={() => onClose(item.id)}
        >
          {labels.close}
        </button>
      </div>
    </section>
  );
}
