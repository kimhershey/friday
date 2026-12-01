/**
 * @file ResolvedList.tsx
 * @description 승인과 권한 창의 지난 결정 탭 — 끝난 승인 요청을 시각, 요청, 등급, 결정으로 보입니다(시안 WPerms).
 * @module features/approval/components/resolved-list/ResolvedList
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useResolvedApprovals } from "@/features/approval/hooks/useResolvedApprovals";
import {
  decisionKind,
  formatRequestTime,
  type DecisionKind,
} from "@/features/approval/lib/approvalView";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ResolvedList.module.css";

/** 결정마다 입히는 색. */
const DECISION_CLASSES: Readonly<Record<DecisionKind, string>> = {
  approvedVoice: styles.ok,
  approvedScreen: styles.ok,
  deniedVoice: styles.bad,
  deniedScreen: styles.bad,
  timedOut: styles.muted,
  cancelled: styles.muted,
};

type ResolvedListProps = {
  /** 활동 기록 창을 엽니다. */
  onOpenActivity: () => void;
};

/**
 * 지난 결정의 목록을 그립니다. 탭이 열려 있는 동안에만 가져옵니다.
 * @param {ResolvedListProps} props - 활동 기록 창을 여는 함수
 * @returns {ReactNode} 목록과 활동 기록으로 가는 단추
 */
export function ResolvedList({ onOpenActivity }: ResolvedListProps): ReactNode {
  const { strings, locale } = useLocale();
  const { items, noticeCode } = useResolvedApprovals();
  const labels = strings.approval.window.resolved;
  const notices = strings.approval.notices;

  return (
    <>
      {items === null && noticeCode === null && <p className={styles.muted}>{labels.loading}</p>}
      {items !== null && items.length === 0 && <p className={styles.muted}>{labels.empty}</p>}
      {items !== null && items.length > 0 && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col" className={styles.head}>
                {labels.columns.time}
              </th>
              <th scope="col" className={styles.head}>
                {labels.columns.request}
              </th>
              <th scope="col" className={styles.head}>
                {labels.columns.grade}
              </th>
              <th scope="col" className={styles.head}>
                {labels.columns.decision}
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => {
              const kind = decisionKind(item);
              return (
                <tr key={item.id} className={styles.row}>
                  <td className={styles.time}>{formatRequestTime(item.resolvedAt, locale)}</td>
                  <td className={styles.request}>{item.title}</td>
                  <td className={styles.number}>{item.grade}</td>
                  <td className={DECISION_CLASSES[kind]}>{labels.decisions[kind]}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(notices, noticeCode, notices.fallback)}
        </p>
      )}
      <button type="button" className={styles.link} onClick={onOpenActivity}>
        {labels.openActivity}
      </button>
    </>
  );
}
