/**
 * @file SchedulesWindowBody.tsx
 * @description 예약 창(FW-07)의 내용 — 목록 탭과, 예약 하나를 만들거나 고치는 탭을 그립니다.
 * @module features/schedule/components/schedules-window/SchedulesWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다. 고치기 탭은 고칠 예약을 골랐을 때만 생깁니다.
 */

"use client";

import { useEffect, useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import {
  ScheduleEditor,
  type ScheduleEditorActions,
} from "@/features/schedule/components/schedule-editor/ScheduleEditor";
import { ScheduleList } from "@/features/schedule/components/schedule-list/ScheduleList";
import { useSchedules } from "@/features/schedule/hooks/useSchedules";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SchedulesWindowBody.module.css";

/** 지금 시각을 다시 읽는 간격(ms). 자정이 지나면 "오늘"과 "내일"이 바뀝니다. */
const CLOCK_MS = 30_000;

/** 열려 있는 고치기 탭: 새 예약이거나, 있는 예약 하나. 없으면 목록만 보입니다. */
type Editing = { mode: "create" } | { mode: "edit"; scheduleId: string } | null;

/**
 * 예약 창의 내용을 그립니다.
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function SchedulesWindowBody(): ReactNode {
  const { strings, t } = useLocale();
  const { board, isLoading, isBusy, noticeCode, create, update, remove, runNow } = useSchedules();
  const [editing, setEditing] = useState<Editing>(null);
  const [now, setNow] = useState<Date>(() => new Date());
  const idPrefix = useId();
  const labels = strings.schedule;
  const panelId = `${idPrefix}-panel`;
  const listTabId = `${idPrefix}-list`;
  const editTabId = `${idPrefix}-edit`;

  // 창이 열려 있는 동안 지금 시각을 가끔 다시 읽습니다.
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), CLOCK_MS);
    return () => window.clearInterval(timer);
  }, []);

  // 고치던 예약이 목록에서 사라졌으면(말로 지웠거나 한 번짜리가 지나감) 고치기 탭을 닫습니다.
  const items = board?.items ?? [];
  const editingId = editing?.mode === "edit" ? editing.scheduleId : null;
  const edited = items.find((item) => item.id === editingId) ?? null;
  const isEditorOpen = editing?.mode === "create" || edited !== null;

  const backToList = (): void => setEditing(null);
  const actions: ScheduleEditorActions = {
    onCreate: create,
    onUpdate: update,
    onRemove: remove,
    onRunNow: runNow,
    onDone: backToList,
  };
  const editTabLabel =
    edited === null ? labels.tabs.create : t("schedule.tabs.edit", { title: edited.title });

  return (
    <div>
      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
        <button
          type="button"
          role="tab"
          id={listTabId}
          aria-selected={!isEditorOpen}
          aria-controls={panelId}
          className={isEditorOpen ? styles.tab : `${styles.tab} ${styles.tabActive}`}
          onClick={backToList}
        >
          {t("schedule.tabs.list", { count: items.length })}
        </button>
        {isEditorOpen && (
          <button
            type="button"
            role="tab"
            id={editTabId}
            aria-selected
            aria-controls={panelId}
            className={`${styles.tab} ${styles.tabActive}`}
          >
            {editTabLabel}
          </button>
        )}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={isEditorOpen ? editTabId : listTabId}
        className={styles.panel}
      >
        {isLoading && <p className={styles.muted}>{labels.loading}</p>}
        {board !== null && !isEditorOpen && (
          <ScheduleList
            board={board}
            now={now}
            onCreate={() => setEditing({ mode: "create" })}
            onEdit={(scheduleId) => setEditing({ mode: "edit", scheduleId })}
          />
        )}
        {isEditorOpen && (
          <ScheduleEditor
            key={edited?.id ?? "create"}
            schedule={edited}
            now={now}
            isBusy={isBusy}
            actions={actions}
          />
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
