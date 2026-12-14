/**
 * @file MemoryWindowBody.tsx
 * @description 기억 창(FW-02)의 내용 — 기억 설정의 스위치, 최대 건수, 건수, 기억 목록과 확인 대기의 두 탭을 그립니다.
 * @module features/memory/components/memory-window/MemoryWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다. 스위치와 탭 줄은 늘 보이고, 탭 안의 목록만 창의 남은 높이 안에서 스크롤됩니다.
 */

"use client";

import { useId, useMemo, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { MemoryLimit } from "@/features/memory/components/memory-limit/MemoryLimit";
import { MemoryListSection } from "@/features/memory/components/memory-list/MemoryListSection";
import { MemoryToggles } from "@/features/memory/components/memory-toggles/MemoryToggles";
import { PendingList } from "@/features/memory/components/pending-list/PendingList";
import { useMemories } from "@/features/memory/hooks/useMemories";
import { formatCount, splitMemories } from "@/features/memory/lib/memoryView";
import { useLocale } from "@/i18n/useLocale";

import styles from "./MemoryWindowBody.module.css";

const TABS = ["list", "pending"] as const;

type TabId = (typeof TABS)[number];

/**
 * 기억 창의 내용을 그립니다.
 * @returns {ReactNode} 스위치, 최대 건수, 건수, 탭과 고른 탭의 내용
 */
export function MemoryWindowBody(): ReactNode {
  const { strings, t, locale } = useLocale();
  const {
    board,
    settings,
    isLoading,
    noticeCode,
    add,
    edit,
    confirm,
    remove,
    changeSetting,
    changeLimit,
  } = useMemories();
  const [activeTab, setActiveTab] = useState<TabId>("list");
  const idPrefix = useId();
  const labels = strings.memory;
  const panelId = `${idPrefix}-panel`;
  const groups = useMemo(() => splitMemories(board?.items ?? []), [board]);

  /** 탭의 이름. 확인 대기 탭에는 기다리는 건수를 붙입니다. */
  const tabLabel = (tab: TabId): string => {
    if (tab === "list") {
      return labels.tabs.list;
    }
    return t("memory.tabs.pending", { count: formatCount(groups.pending.length, locale) });
  };

  return (
    <div className={styles.window}>
      {settings !== null && <MemoryToggles settings={settings} onChange={changeSetting} />}
      {settings !== null && board !== null && (
        <MemoryLimit
          limit={{ maxCount: settings.maxCount, total: board.total }}
          onSave={changeLimit}
        />
      )}
      {board !== null && (
        <p className={styles.count}>
          {t("memory.count", {
            total: formatCount(board.total, locale),
            max: formatCount(board.maxCount, locale),
          })}
        </p>
      )}

      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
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

      <div id={panelId} role="tabpanel" aria-labelledby={`${idPrefix}-${activeTab}`} className={styles.panel}>
        {isLoading && <p className={styles.muted}>{labels.loading}</p>}
        {!isLoading && activeTab === "list" && (
          <MemoryListSection
            items={groups.listed}
            actions={{ onAdd: add, onEdit: edit, onDelete: remove }}
          />
        )}
        {!isLoading && activeTab === "pending" && (
          <PendingList items={groups.pending} onConfirm={confirm} onDelete={remove} />
        )}
        {noticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(labels.notices, noticeCode, labels.notices.fallback)}
          </p>
        )}
      </div>
    </div>
  );
}
