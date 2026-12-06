/**
 * @file SpeechTroubleCard.tsx
 * @description 알림 판의 카드 하나 — 음성을 만들지 못해 답을 소리로 들려주지 못했음을 알립니다(VR-18).
 * @module features/notice/components/notice-panel/SpeechTroubleCard
 *
 * 단추가 없습니다. 음성을 다시 만들 수 있게 되면 백엔드가 알려 와 스스로 사라집니다.
 */

"use client";

import type { ReactNode } from "react";

import { useLocale } from "@/i18n/useLocale";

import styles from "./NoticePanel.module.css";

/**
 * 음성을 만들지 못한다는 카드를 그립니다.
 * @returns {ReactNode} 카드
 */
export function SpeechTroubleCard(): ReactNode {
  const { strings } = useLocale();
  const labels = strings.notice.speechTrouble;

  return (
    <section className={styles.card} aria-label={labels.label} data-solid>
      <div className={styles.header}>
        <span className={styles.label}>{labels.label}</span>
        <span className={`${styles.status} ${styles.failed}`}>{labels.status}</span>
      </div>
      <h2 className={styles.title}>{labels.title}</h2>
      <p className={styles.summary}>{labels.summary}</p>
    </section>
  );
}
