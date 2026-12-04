/**
 * @file CollectedRecords.tsx
 * @description 학습 데이터 창(FW-08)의 내보내기 탭 — 민감한 도구의 결과를 모으지 않는 스위치와 모은 기록을 지우는 단추입니다(TR-13).
 * @module features/feedback/components/export-panel/CollectedRecords
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { useCollectedRecords } from "@/features/feedback/hooks/useCollectedRecords";
import { formatSampleCount } from "@/features/feedback/lib/sampleView";
import { useLocale } from "@/i18n/useLocale";

import styles from "./CollectedRecords.module.css";

type CollectedRecordsProps = {
  /** 모은 기록을 지운 뒤에 부릅니다. 탭의 수와 미리 보기를 다시 가져오게 합니다. */
  onCleared: () => Promise<void>;
};

/**
 * 스위치 한 줄과, 한 번 더 확인을 받는 지우기 단추를 그립니다.
 * @param {CollectedRecordsProps} props - 지운 뒤의 동작
 * @returns {ReactNode} 스위치, 단추, 확인 줄, 결과
 */
export function CollectedRecords({ onCleared }: CollectedRecordsProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const { isExcluding, isClearing, cleared, noticeCode, changeExclusion, clear } =
    useCollectedRecords();
  const [isConfirming, setIsConfirming] = useState(false);
  const labels = strings.feedback.data.export.collected;

  /** 확인을 받은 뒤 모은 기록을 지우고, 지웠으면 화면을 최신으로 맞춥니다. */
  const handleClear = async (): Promise<void> => {
    const isCleared = await clear();
    setIsConfirming(false);
    if (isCleared) {
      await onCleared();
    }
  };

  return (
    <div className={styles.section}>
      {/* 1) 민감한 도구의 결과는 모으지 않기 */}
      {isExcluding !== null && (
        <label className={styles.row}>
          <span className={styles.text}>
            {labels.sensitive.label}
            <span className={styles.note}>{labels.sensitive.note}</span>
          </span>
          <input
            type="checkbox"
            role="switch"
            className={styles.toggle}
            checked={isExcluding}
            onChange={(event) => void changeExclusion(event.target.checked)}
          />
        </label>
      )}

      {/* 2) 모은 기록 지우기 */}
      <div className={styles.row}>
        <span className={styles.text}>
          {labels.clear.label}
          <span className={styles.note}>{labels.clear.note}</span>
        </span>
        {!isConfirming && (
          <button
            type="button"
            className={styles.dangerButton}
            disabled={isClearing}
            onClick={() => setIsConfirming(true)}
          >
            {labels.clear.action}
          </button>
        )}
      </div>
      {isConfirming && (
        <div className={styles.confirm} role="group" aria-label={labels.clear.label}>
          <p className={styles.confirmText}>{labels.clear.confirm}</p>
          <div className={styles.actions}>
            <button
              type="button"
              className={styles.dangerButton}
              disabled={isClearing}
              onClick={() => void handleClear()}
            >
              {labels.clear.confirmAction}
            </button>
            <button
              type="button"
              className={styles.quietButton}
              disabled={isClearing}
              onClick={() => setIsConfirming(false)}
            >
              {labels.clear.keep}
            </button>
          </div>
        </div>
      )}

      {/* 3) 결과와 오류 */}
      {cleared !== null && noticeCode === null && (
        <p className={styles.done} role="status">
          {t("feedback.data.export.collected.clear.done", {
            samples: formatSampleCount(cleared.samples, locale),
            feedback: formatSampleCount(cleared.feedback, locale),
            inputs: formatSampleCount(cleared.inputs, locale),
          })}
        </p>
      )}
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.feedback.data.notices, noticeCode, strings.feedback.data.notices.fallback)}
        </p>
      )}
    </div>
  );
}
