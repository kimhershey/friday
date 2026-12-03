/**
 * @file DataWindowBody.tsx
 * @description 학습 데이터 창(FW-08)의 내용 — 모으기 스위치와 후보, 확정, 제외의 세 탭을 그립니다(TR-11, TR-13).
 * @module features/feedback/components/data-window/DataWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다.
 */

"use client";

import { useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { CandidateList } from "@/features/feedback/components/candidate-list/CandidateList";
import { CollectionToggle } from "@/features/feedback/components/collection-toggle/CollectionToggle";
import { ConfirmedList } from "@/features/feedback/components/confirmed-list/ConfirmedList";
import { ExcludedList } from "@/features/feedback/components/excluded-list/ExcludedList";
import { useTrainingSamples } from "@/features/feedback/hooks/useTrainingSamples";
import { countOfTab, formatSampleCount } from "@/features/feedback/lib/sampleView";
import { SAMPLE_TABS, type SampleTab } from "@/features/feedback/types/sample";
import { useLocale } from "@/i18n/useLocale";

import styles from "./DataWindowBody.module.css";

/**
 * 학습 데이터 창의 내용을 그립니다.
 * @returns {ReactNode} 스위치, 탭과 고른 탭의 내용
 */
export function DataWindowBody(): ReactNode {
  const { strings, t, locale } = useLocale();
  const [activeTab, setActiveTab] = useState<SampleTab>("candidate");
  const { items, counts, isCollecting, noticeCode, decide, changeCollection } =
    useTrainingSamples(activeTab);
  const idPrefix = useId();
  const labels = strings.feedback.data;
  const panelId = `${idPrefix}-panel`;

  /** 탭의 이름. 수를 알면 뒤에 붙입니다. */
  const tabLabel = (tab: SampleTab): string => {
    if (counts === null) {
      return labels.tabNames[tab];
    }
    const count = formatSampleCount(countOfTab(counts, tab), locale);
    return t("feedback.data.tabWithCount", { name: labels.tabNames[tab], count });
  };

  // 한 번에 가져오는 수보다 많으면 일부만 보인다고 알립니다.
  const shownCount = items?.length ?? 0;
  const isTruncated = counts !== null && items !== null && countOfTab(counts, activeTab) > shownCount;

  return (
    <div>
      {isCollecting !== null && (
        <CollectionToggle isCollecting={isCollecting} onChange={changeCollection} />
      )}

      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
        {SAMPLE_TABS.map((tab) => (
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
        {items === null && noticeCode === null && <p className={styles.muted}>{labels.loading}</p>}
        {items !== null && activeTab === "candidate" && (
          <CandidateList items={items} onDecide={decide} />
        )}
        {items !== null && activeTab === "confirmed" && (
          <ConfirmedList items={items} onDecide={decide} />
        )}
        {items !== null && activeTab === "excluded" && (
          <ExcludedList items={items} onDecide={decide} />
        )}
        {isTruncated && (
          <p className={styles.muted}>
            {t("feedback.data.truncated", { count: formatSampleCount(shownCount, locale) })}
          </p>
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
