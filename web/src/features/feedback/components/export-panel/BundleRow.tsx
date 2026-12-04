/**
 * @file BundleRow.tsx
 * @description 학습 데이터 창(FW-08)의 내보내기 탭 — 묶음 하나의 줄입니다. 상태, 표본 수, 크기, 체크섬, 폴더와 지우기를 보입니다.
 * @module features/feedback/components/export-panel/BundleRow
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { formatBundleSize, progressPercent, shortChecksum } from "@/features/feedback/lib/bundleView";
import { formatSampleCount, formatSampleTime } from "@/features/feedback/lib/sampleView";
import type { ExportBundle } from "@/features/feedback/types/export";
import { useLocale } from "@/i18n/useLocale";

import styles from "./BundleSection.module.css";

type BundleRowProps = {
  bundle: ExportBundle;
  /** 지우기를 한 번 눌러 확인을 기다리는 중인지 */
  isConfirmingDelete: boolean;
  /** 지우기 확인을 기다리는 묶음을 정합니다. null이면 거둡니다. */
  onAskDelete: (exportId: string | null) => void;
  onCancel: (exportId: string) => Promise<void>;
  onDelete: (exportId: string) => Promise<void>;
};

/**
 * 묶음 하나의 줄을 그립니다.
 * @param {BundleRowProps} props - 묶음과 동작
 * @returns {ReactNode} 묶음의 줄
 */
export function BundleRow({
  bundle,
  isConfirmingDelete,
  onAskDelete,
  onCancel,
  onDelete,
}: BundleRowProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const labels = strings.feedback.data.export.bundles;
  const isBuilding = bundle.status === "building";
  const isReady = bundle.status === "ready";
  const percent = progressPercent(bundle.progress);

  let stepName: string = labels.steps.waiting;
  if (bundle.step !== null) {
    stepName = labels.steps[bundle.step];
  }

  return (
    <li className={styles.item}>
      <div className={styles.itemHead}>
        <span className={styles.version}>
          {t("feedback.data.export.bundles.version", { version: bundle.version })}
        </span>
        <span className={styles.status} data-status={bundle.status}>
          {labels.statuses[bundle.status]}
        </span>
        <span className={styles.date}>{formatSampleTime(bundle.createdAt)}</span>

        {/* 동작: 만드는 중이면 멈추기, 아니면 지우기(한 번 더 확인) */}
        {isBuilding && (
          <button
            type="button"
            className={styles.quietButton}
            onClick={() => void onCancel(bundle.id)}
          >
            {labels.actions.cancel}
          </button>
        )}
        {!isBuilding && !isConfirmingDelete && (
          <button
            type="button"
            className={styles.quietButton}
            aria-label={t("feedback.data.export.bundles.actions.deleteLabel", {
              version: bundle.version,
            })}
            onClick={() => onAskDelete(bundle.id)}
          >
            {labels.actions.delete}
          </button>
        )}
        {!isBuilding && isConfirmingDelete && (
          <>
            <button
              type="button"
              className={styles.dangerButton}
              onClick={() => void onDelete(bundle.id)}
            >
              {labels.actions.confirmDelete}
            </button>
            <button type="button" className={styles.quietButton} onClick={() => onAskDelete(null)}>
              {labels.actions.keep}
            </button>
          </>
        )}
      </div>

      {/* 만드는 중: 단계와 진행 */}
      {isBuilding && (
        <div className={styles.progressRow}>
          <progress
            className={styles.progress}
            max={100}
            value={percent}
            aria-label={t("feedback.data.export.bundles.progressLabel", {
              version: bundle.version,
            })}
          />
          <span className={styles.detail}>
            {t("feedback.data.export.bundles.progress", { step: stepName, percent })}
          </span>
        </div>
      )}

      {/* 준비됨: 표본 수, 가린 곳, 크기, 체크섬, 폴더 */}
      {isReady && (
        <>
          <p className={styles.detail}>
            {t("feedback.data.export.bundles.summary", {
              samples: formatSampleCount(bundle.sampleCount, locale),
              masks: formatSampleCount(bundle.maskCount, locale),
              size: formatBundleSize(bundle.totalBytes),
            })}
          </p>
          <p className={styles.mono}>
            {t("feedback.data.export.bundles.checksum", { checksum: shortChecksum(bundle.checksum) })}
          </p>
          {bundle.folder !== null && <p className={styles.mono}>{bundle.folder}</p>}
        </>
      )}

      {/* 실패: 까닭 */}
      {bundle.status === "failed" && (
        <p className={styles.detail}>
          {pickLabel(labels.errors, bundle.errorCode ?? "", labels.errors.fallback)}
        </p>
      )}
    </li>
  );
}
