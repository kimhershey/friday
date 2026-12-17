/**
 * @file ActivityWindowBody.tsx
 * @description 활동 기록 창(FW-05)의 내용 — 거르기 줄, 기록 목록, 고른 기록의 자세한 내용을 그립니다.
 * @module features/activity/components/activity-window/ActivityWindowBody
 *
 * 활동 기록은 읽기만 합니다. 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다.
 * 찾기 칸과 목록의 머리 줄은 창의 위에 남기고, 그 아래(기록 줄, 더 보기, 자세한 내용, 안내)만 굴립니다.
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { ActivityDetail } from "@/features/activity/components/activity-detail/ActivityDetail";
import { ActivityFilters } from "@/features/activity/components/activity-filters/ActivityFilters";
import { ActivityTable, ActivityTableHead } from "@/features/activity/components/activity-table/ActivityTable";
import { useActivities } from "@/features/activity/hooks/useActivities";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ActivityWindowBody.module.css";

/**
 * 활동 기록 창의 내용을 그립니다.
 * @returns {ReactNode} 거르기 줄, 목록, 자세한 내용, 안내
 */
export function ActivityWindowBody(): ReactNode {
  const { strings, t } = useLocale();
  const view = useActivities();
  const labels = strings.activity;
  const { page, filters, selectedId } = view;

  // 보일 값을 미리 정합니다.
  const items = page?.items ?? [];
  const selected = items.find((item) => item.id === selectedId) ?? null;
  const hasMore = page !== null && items.length < page.total;
  const isEmpty = page !== null && items.length === 0;
  const withDate = filters.period !== "today";

  return (
    <div className={styles.layout}>
      <div className={styles.top}>
        <ActivityFilters filters={filters} onChange={view.changeFilters} />
        {items.length > 0 && (
          <div className={styles.headRow}>
            <ActivityTableHead withDate={withDate} />
          </div>
        )}
      </div>

      <div className={styles.scroll}>
        {page === null && view.noticeCode === null && <p className={styles.muted}>{labels.loading}</p>}
        {isEmpty && <p className={styles.muted}>{labels.empty}</p>}
        {items.length > 0 && (
          <ActivityTable
            items={items}
            selectedId={selectedId}
            withDate={withDate}
            onSelect={view.toggleSelected}
          />
        )}
        {hasMore && (
          <div className={styles.more}>
            <span className={styles.shown}>
              {t("activity.shown", { total: page.total, count: items.length })}
            </span>
            <button
              type="button"
              className={styles.moreButton}
              disabled={view.isLoadingMore}
              onClick={() => void view.loadMore()}
            >
              {labels.more}
            </button>
          </div>
        )}

        {selected !== null && <ActivityDetail activity={selected} />}
        {view.noticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(labels.notices, view.noticeCode, labels.notices.fallback)}
          </p>
        )}
        <p className={styles.note}>{labels.note}</p>
      </div>
    </div>
  );
}
