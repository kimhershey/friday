/**
 * @file NoticePanel.tsx
 * @description 알림 판(HD-06) — 지금 울리는 알람과 알림, 음성을 만들지 못한다는 알림, 예약을 수행한 결과를 카드로 쌓아 보입니다.
 * @module features/notice/components/notice-panel/NoticePanel
 *
 * 울리는 것을 먼저, 음성의 알림과 결과를 그 아래에 놓습니다. 보일 것이 없으면 아무것도 그리지 않습니다.
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import type { NoticesView } from "@/features/notice/hooks/useNotices";
import { useLocale } from "@/i18n/useLocale";

import styles from "./NoticePanel.module.css";
import { ResultCard } from "./ResultCard";
import { RingingCard } from "./RingingCard";
import { SpeechTroubleCard } from "./SpeechTroubleCard";

type NoticePanelProps = {
  /** 알림 판에 보일 목록과 단추의 동작 */
  notices: NoticesView;
};

/**
 * 알림 판을 그립니다.
 * @param {NoticePanelProps} props - 목록과 동작
 * @returns {ReactNode} 카드의 묶음. 보일 것이 없으면 null
 */
export function NoticePanel({ notices }: NoticePanelProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.notice;
  const { ringing, results, isSpeechFailing, busyId, noticeCode } = notices;

  const hasCards = ringing.length > 0 || results.length > 0 || isSpeechFailing;
  if (!hasCards) {
    return null;
  }

  const dismiss = (runId: string): void => void notices.dismiss(runId);
  const snooze = (runId: string): void => void notices.snooze(runId);
  const closeResult = (runId: string): void => void notices.closeResult(runId);

  return (
    <div className={styles.list} role="region" aria-label={labels.panelLabel} aria-live="polite">
      {ringing.map((item) => (
        <RingingCard
          key={item.id}
          item={item}
          isBusy={busyId === item.id}
          onDismiss={dismiss}
          onSnooze={snooze}
        />
      ))}
      {noticeCode !== null && (
        <p className={styles.notice} role="alert" data-solid>
          {pickLabel(labels.notices, noticeCode, labels.notices.fallback)}
        </p>
      )}
      {isSpeechFailing && <SpeechTroubleCard />}
      {results.map((item) => (
        <ResultCard
          key={item.id}
          item={item}
          isBusy={busyId === item.id}
          onClose={closeResult}
        />
      ))}
    </div>
  );
}
