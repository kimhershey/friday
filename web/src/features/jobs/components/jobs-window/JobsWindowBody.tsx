/**
 * @file JobsWindowBody.tsx
 * @description 작업 창(FW-04)의 내용 — 진행 중인 작업의 탭과 끝난 작업의 탭을 그립니다(UI-04).
 * @module features/jobs/components/jobs-window/JobsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다. 작업을 실제로 돌리는 것은 작업 실행기이고,
 * 이 창은 줄 세운 작업의 진행을 읽고 취소를 요청합니다.
 */

"use client";

import { useEffect, useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { RunningJobCard } from "@/features/jobs/components/job-card/RunningJobCard";
import { FinishedJobRow } from "@/features/jobs/components/job-history/FinishedJobRow";
import { useJobs } from "@/features/jobs/hooks/useJobs";
import { splitJobs } from "@/features/jobs/lib/jobView";
import type { JobRelatedWindow } from "@/features/jobs/types/job";
import { useLocale } from "@/i18n/useLocale";

import styles from "./JobsWindowBody.module.css";

/** 걸린 시간을 다시 세는 간격(ms). */
const CLOCK_MS = 1000;

type JobsTab = "running" | "finished";

type JobsWindowBodyProps = {
  /** 작업을 만든 기능 창(모델, 학습 데이터, 설정)을 엽니다. 기능 창을 열 수 없는 곳(보조 모니터의 판)에서는 비웁니다. */
  onOpenRelated?: (window: JobRelatedWindow) => void;
};

/**
 * 작업 창의 내용을 그립니다.
 * @param {JobsWindowBodyProps} props - 관련된 기능 창을 여는 동작
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function JobsWindowBody({ onOpenRelated }: JobsWindowBodyProps): ReactNode {
  const { strings, t } = useLocale();
  const { board, isLoading, noticeCode, selectedId, detail, select, cancel } = useJobs();
  const [tab, setTab] = useState<JobsTab>("running");
  const [now, setNow] = useState<Date>(() => new Date());
  const idPrefix = useId();
  const labels = strings.jobs;
  const panelId = `${idPrefix}-panel`;
  const runningTabId = `${idPrefix}-running`;
  const finishedTabId = `${idPrefix}-finished`;

  const { running, finished } = splitJobs(board?.items ?? []);
  const hasRunning = running.length > 0;

  // 진행 중인 작업이 있는 동안에만 걸린 시간을 다시 셉니다.
  useEffect(() => {
    if (!hasRunning) {
      return;
    }
    const timer = window.setInterval(() => setNow(new Date()), CLOCK_MS);
    return () => window.clearInterval(timer);
  }, [hasRunning]);

  /** 끝난 작업의 진행 기록을 펼치거나, 펼쳐져 있으면 접습니다. */
  const toggleRecord = (jobId: string): void => {
    select(selectedId === jobId ? null : jobId);
  };
  const isRunningTab = tab === "running";

  return (
    <div>
      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
        <button
          type="button"
          role="tab"
          id={runningTabId}
          aria-selected={isRunningTab}
          aria-controls={panelId}
          className={isRunningTab ? `${styles.tab} ${styles.tabActive}` : styles.tab}
          onClick={() => setTab("running")}
        >
          {t("jobs.tabs.running", { count: board?.unfinishedCount ?? 0 })}
        </button>
        <button
          type="button"
          role="tab"
          id={finishedTabId}
          aria-selected={!isRunningTab}
          aria-controls={panelId}
          className={isRunningTab ? styles.tab : `${styles.tab} ${styles.tabActive}`}
          onClick={() => setTab("finished")}
        >
          {labels.tabs.finished}
        </button>
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={isRunningTab ? runningTabId : finishedTabId}
        className={styles.panel}
      >
        {isLoading && <p className={styles.muted}>{labels.loading}</p>}

        {/* 진행 중: 기다리거나 수행 중인 작업의 카드 */}
        {board !== null && isRunningTab && (
          <>
            {!hasRunning && <p className={styles.muted}>{labels.emptyRunning}</p>}
            <ul className={styles.list}>
              {running.map((job) => (
                <RunningJobCard
                  key={job.id}
                  job={job}
                  now={now}
                  onCancel={cancel}
                  onOpenRelated={onOpenRelated}
                />
              ))}
            </ul>
            <p className={styles.note}>{labels.cancelNote}</p>
          </>
        )}

        {/* 끝난 작업: 새것부터, 줄마다 펼쳐 보는 진행 기록 */}
        {board !== null && !isRunningTab && (
          <>
            {finished.length === 0 && <p className={styles.muted}>{labels.emptyFinished}</p>}
            <ul className={styles.list}>
              {finished.map((job) => (
                <FinishedJobRow
                  key={job.id}
                  job={job}
                  now={now}
                  record={{ isOpen: selectedId === job.id, detail, onToggle: toggleRecord }}
                  onOpenRelated={onOpenRelated}
                />
              ))}
            </ul>
          </>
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
