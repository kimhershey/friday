/**
 * @file RingingCard.tsx
 * @description 알림 판의 카드 하나 — 지금 울리는 알람이나 알림을 보이고, 끄거나 5분 뒤로 미룹니다(시안 Notice).
 * @module features/notice/components/notice-panel/RingingCard
 */

"use client";

import type { ReactNode } from "react";

import { formatClock } from "@/features/notice/lib/noticeView";
import { SNOOZE_MINUTES, type RingingItem } from "@/features/notice/types/notice";
import { useLocale } from "@/i18n/useLocale";

import styles from "./NoticePanel.module.css";

type RingingCardProps = {
  /** 울리는 알람이나 알림 */
  item: RingingItem;
  /** 이 카드의 요청을 보내고 있는지 */
  isBusy: boolean;
  /** "끄기"를 눌렀을 때 */
  onDismiss: (runId: string) => void;
  /** "5분 뒤 다시"를 눌렀을 때 */
  onSnooze: (runId: string) => void;
};

/**
 * 울리는 알람이나 알림 하나의 카드를 그립니다.
 * @param {RingingCardProps} props - 항목, 상태, 단추의 동작
 * @returns {ReactNode} 카드
 */
export function RingingCard({ item, isBusy, onDismiss, onSnooze }: RingingCardProps): ReactNode {
  const { locale, strings, t } = useLocale();
  const labels = strings.notice.ringing;

  return (
    <section
      className={`${styles.card} ${styles.ringing}`}
      aria-label={labels.kinds[item.kind]}
      data-solid
    >
      <div className={styles.header}>
        <span className={styles.label}>{labels.kinds[item.kind]}</span>
        <span className={styles.time}>{formatClock(item.expectedAt, locale)}</span>
      </div>
      <h2 className={styles.title}>{item.title}</h2>
      <div className={styles.actions}>
        <button
          type="button"
          className={`${styles.button} ${styles.primary} ${styles.wide}`}
          disabled={isBusy}
          onClick={() => onDismiss(item.id)}
        >
          {labels.dismiss}
        </button>
        <button
          type="button"
          className={`${styles.button} ${styles.wide}`}
          disabled={isBusy}
          onClick={() => onSnooze(item.id)}
        >
          {t("notice.ringing.snooze", { minutes: SNOOZE_MINUTES })}
        </button>
      </div>
      <p className={styles.hint}>{labels.hints[item.kind]}</p>
    </section>
  );
}
