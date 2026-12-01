/**
 * @file StopNotice.tsx
 * @description 대화 판의 멈춘 알림 — 턴을 멈췄을 때 도구로 어디까지 했는지 적습니다(AG-03).
 * @module features/chat/components/stop-notice/StopNotice
 */

"use client";

import type { ReactNode } from "react";

import { stopReportLines } from "@/features/chat/lib/stopReport";
import type { StopReport } from "@/features/chat/types/chat";
import { useLocale } from "@/i18n/useLocale";

import styles from "./StopNotice.module.css";

type StopNoticeProps = {
  /** 멈출 때까지 한 일 */
  report: StopReport;
  /** 멈춘 시각을 적은 글 */
  time: string;
};

/**
 * 멈춘 알림 하나를 그립니다.
 * @param {StopNoticeProps} props - 멈출 때까지 한 일과 멈춘 시각
 * @returns {ReactNode} 알림
 */
export function StopNotice({ report, time }: StopNoticeProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.chat.stopNotice;
  const lines = stopReportLines(report);

  return (
    <li className={styles.notice}>
      <div className={styles.title}>{t("chat.stopNotice.caption", { time })}</div>
      <dl className={styles.lines}>
        {lines.map((line) => (
          <div key={line.kind} className={styles.line}>
            <dt className={styles.kind}>{labels.kinds[line.kind]}</dt>
            <dd className={styles.titles}>{line.titles.join(labels.separator)}</dd>
          </div>
        ))}
      </dl>
    </li>
  );
}
