/**
 * @file ApprovalsWindowBody.tsx
 * @description 승인과 권한 창(FW-03)의 내용 — 기다리는 요청, 등급, 지난 결정의 세 탭을 그립니다.
 * @module features/approval/components/approvals-window/ApprovalsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다. 기다리는 요청은 주 화면이 상태 스트림으로 받아 넘깁니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { GradeTable } from "@/features/approval/components/grade-table/GradeTable";
import { PendingCards } from "@/features/approval/components/pending-cards/PendingCards";
import { ResolvedList } from "@/features/approval/components/resolved-list/ResolvedList";
import type { ApprovalsView } from "@/features/approval/hooks/useApprovals";
import type { ApprovalDecision } from "@/features/approval/types/approval";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ApprovalsWindowBody.module.css";

const TABS = ["pending", "grades", "resolved"] as const;

type TabId = (typeof TABS)[number];

type ApprovalsWindowBodyProps = {
  /** 기다리는 요청과 그것에 답하는 동작 */
  approvals: ApprovalsView;
  /** 활동 기록 창을 엽니다. */
  onOpenActivity: () => void;
  /** 도구 창을 엽니다(도구별 기본 등급). */
  onOpenTools: () => void;
};

/**
 * 승인과 권한 창의 내용을 그립니다.
 * @param {ApprovalsWindowBodyProps} props - 기다리는 요청, 활동 기록 창과 도구 창을 여는 함수
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function ApprovalsWindowBody({
  approvals,
  onOpenActivity,
  onOpenTools,
}: ApprovalsWindowBodyProps): ReactNode {
  const { strings, t } = useLocale();
  const [activeTab, setActiveTab] = useState<TabId>("pending");
  const idPrefix = useId();
  const labels = strings.approval;
  const panelId = `${idPrefix}-panel`;

  /** 탭의 이름. 기다리는 요청 탭에는 건수를 붙입니다. */
  const tabLabel = (tab: TabId): string => {
    if (tab === "pending") {
      return t("approval.window.tabs.pending", { count: approvals.pending.items.length });
    }
    return labels.window.tabs[tab];
  };
  const decide = (approvalId: string, decision: ApprovalDecision): void => {
    void approvals.decide(approvalId, decision);
  };

  return (
    <div>
      <div className={styles.tabs} role="tablist" aria-label={labels.window.tabsLabel}>
        {TABS.map((tab) => (
          <button
            key={tab}
            type="button"
            role="tab"
            id={`${idPrefix}-${tab}`}
            aria-selected={activeTab === tab}
            aria-controls={panelId}
            className={activeTab === tab ? `${styles.tab} ${styles.tabActive}` : styles.tab}
            onClick={() => setActiveTab(tab)}
          >
            {tabLabel(tab)}
          </button>
        ))}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`${idPrefix}-${activeTab}`}
        className={styles.panel}
      >
        {activeTab === "pending" && (
          <>
            <PendingCards
              pending={approvals.pending}
              nowMs={approvals.nowMs}
              busyId={approvals.busyId}
              onDecide={decide}
            />
            {approvals.noticeCode !== null && (
              <p className={styles.notice} role="alert">
                {pickLabel(labels.notices, approvals.noticeCode, labels.notices.fallback)}
              </p>
            )}
          </>
        )}
        {activeTab === "grades" && <GradeTable onOpenTools={onOpenTools} />}
        {activeTab === "resolved" && <ResolvedList onOpenActivity={onOpenActivity} />}
      </div>
    </div>
  );
}
