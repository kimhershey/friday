/**
 * @file JobsWindowBody.tsx
 * @description 작업 창(FW-04)의 내용 — 진행 중인 작업, 끝난 작업, 저장된 절차의 탭을 그립니다(UI-04, AG-07).
 * @module features/jobs/components/jobs-window/JobsWindowBody
 *
 * 창의 틀(제목 줄, 옮기기, 닫기)은 주 화면이 씌웁니다. 작업을 실제로 돌리는 것은 작업 실행기이고,
 * 이 창은 줄 세운 작업의 진행을 읽고 취소를 요청합니다. 저장된 절차는 대화 판에 글로 시켜 실행합니다.
 */

"use client";

import { useEffect, useId, useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { RunningJobCard } from "@/features/jobs/components/job-card/RunningJobCard";
import { FinishedJobRow } from "@/features/jobs/components/job-history/FinishedJobRow";
import { useJobs } from "@/features/jobs/hooks/useJobs";
import { splitJobs } from "@/features/jobs/lib/jobView";
import type { JobRelatedWindow } from "@/features/jobs/types/job";
import { ProcedureList } from "@/features/procedures/components/procedure-list/ProcedureList";
import { useProcedures } from "@/features/procedures/hooks/useProcedures";
import { useLocale } from "@/i18n/useLocale";

import styles from "./JobsWindowBody.module.css";

/** 걸린 시간을 다시 세는 간격(ms). */
const CLOCK_MS = 1000;

type JobsTab = "running" | "finished" | "procedures";

type JobsWindowBodyProps = {
  /** 작업을 만든 기능 창(모델, 학습 데이터, 설정)을 엽니다. 기능 창을 열 수 없는 곳(보조 모니터의 판)에서는 비웁니다. */
  onOpenRelated?: (window: JobRelatedWindow) => void;
  /** 대화 판에 글로 시킵니다. 저장된 절차의 실행 단추가 씁니다. 대화 판이 없는 곳(보조 모니터의 판)에서는 비웁니다. */
  onAsk?: (text: string) => void;
};

/**
 * 작업 창의 내용을 그립니다.
 * @param {JobsWindowBodyProps} props - 관련된 기능 창을 여는 동작, 대화 판에 시키는 동작
 * @returns {ReactNode} 탭과 고른 탭의 내용
 */
export function JobsWindowBody({ onOpenRelated, onAsk }: JobsWindowBodyProps): ReactNode {
  const { strings, t } = useLocale();
  const { board, isLoading, noticeCode, selectedId, detail, select, cancel } = useJobs();
  const procedures = useProcedures();
  const [tab, setTab] = useState<JobsTab>("running");
  const [now, setNow] = useState<Date>(() => new Date());
  const idPrefix = useId();
  const labels = strings.jobs;
  const panelId = `${idPrefix}-panel`;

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
  const isFinishedTab = tab === "finished";
  const isProceduresTab = tab === "procedures";
  const isTabLoading = isProceduresTab ? procedures.isLoading : isLoading;
  const tabNoticeCode = isProceduresTab ? procedures.noticeCode : noticeCode;

  // 탭 줄: 진행 중인 작업, 끝난 작업, 저장된 절차(AG-07).
  const tabs: readonly { id: JobsTab; label: string }[] = [
    { id: "running", label: t("jobs.tabs.running", { count: board?.unfinishedCount ?? 0 }) },
    { id: "finished", label: labels.tabs.finished },
    {
      id: "procedures",
      label: t("jobs.tabs.procedures", { count: procedures.board?.items.length ?? 0 }),
    },
  ];

  return (
    <div>
      <div className={styles.tabs} role="tablist" aria-label={labels.tabsLabel}>
        {tabs.map((item) => {
          const isSelected = item.id === tab;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              id={`${idPrefix}-${item.id}`}
              aria-selected={isSelected}
              aria-controls={panelId}
              className={isSelected ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => setTab(item.id)}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`${idPrefix}-${tab}`}
        className={styles.panel}
      >
        {isTabLoading && <p className={styles.muted}>{labels.loading}</p>}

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
        {board !== null && isFinishedTab && (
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

        {/* 저장된 절차: 이름을 붙여 저장한 여러 단계 작업 */}
        {isProceduresTab && <ProcedureList view={procedures} now={now} onAsk={onAsk} />}

        {tabNoticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(labels.notices, tabNoticeCode, labels.notices.fallback)}
          </p>
        )}
      </div>
    </div>
  );
}
