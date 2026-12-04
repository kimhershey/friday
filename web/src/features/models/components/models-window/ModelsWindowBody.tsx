/**
 * @file ModelsWindowBody.tsx
 * @description 모델 창(FW-01)의 내용 — 자리 배정, 가져온 모델, 학습 결과물의 세 탭을 그립니다.
 * @module features/models/components/models-window/ModelsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { ImportForm } from "@/features/models/components/import-form/ImportForm";
import { ModelList } from "@/features/models/components/model-list/ModelList";
import { SlotBoardSection } from "@/features/models/components/slot-board/SlotBoardSection";
import { TrainedResultsSection } from "@/features/models/components/trained-results/TrainedResultsSection";
import { useModels } from "@/features/models/hooks/useModels";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ModelsWindowBody.module.css";

const TABS = ["slots", "imported", "trained"] as const;

type TabId = (typeof TABS)[number];

/**
 * 모델 창의 내용을 그립니다.
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function ModelsWindowBody(): ReactNode {
  const { strings } = useLocale();
  const { models, isLoading, noticeCode, refresh, runAction, remove } = useModels();
  const [activeTab, setActiveTab] = useState<TabId>("slots");
  const [isImportOpen, setIsImportOpen] = useState(false);
  const idPrefix = useId();
  const labels = strings.models;
  const panelId = `${idPrefix}-panel`;

  return (
    <div>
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
            {labels.tabs[tab]}
          </button>
        ))}
      </div>

      <div id={panelId} role="tabpanel" aria-labelledby={`${idPrefix}-${activeTab}`} className={styles.panel}>
        {isLoading && <p className={styles.muted}>{labels.loading}</p>}
        {!isLoading && activeTab === "slots" && <SlotBoardSection models={models} />}
        {!isLoading && activeTab === "imported" && (
          <>
            <ModelList models={models} onAction={runAction} onDelete={remove} />
            {noticeCode !== null && (
              <p className={styles.notice} role="alert">
                {pickLabel(labels.notices, noticeCode, labels.notices.fallback)}
              </p>
            )}
            <p className={styles.note}>{labels.imported.note}</p>
            {!isImportOpen && (
              <button type="button" className={styles.primaryButton} onClick={() => setIsImportOpen(true)}>
                {labels.imported.importButton}
              </button>
            )}
            {isImportOpen && <ImportForm models={models} onChanged={refresh} onClose={() => setIsImportOpen(false)} />}
          </>
        )}
        {!isLoading && activeTab === "trained" && <TrainedResultsSection onSlotsChanged={refresh} />}
      </div>
    </div>
  );
}
