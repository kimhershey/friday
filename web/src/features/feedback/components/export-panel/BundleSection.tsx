/**
 * @file BundleSection.tsx
 * @description 학습 데이터 창(FW-08)의 내보내기 탭 — 묶음을 만드는 단추와 만든 묶음의 목록입니다(TR-01, TR-06).
 * @module features/feedback/components/export-panel/BundleSection
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { BundleRow } from "@/features/feedback/components/export-panel/BundleRow";
import { useExportBundles } from "@/features/feedback/hooks/useExportBundles";
import { useLocale } from "@/i18n/useLocale";

import styles from "./BundleSection.module.css";

type BundleSectionProps = {
  /** 확정한 표본의 수. 0이면 묶음을 만들 수 없습니다. */
  sampleCount: number;
};

/**
 * 묶음을 만드는 단추와 만든 묶음의 목록을 그립니다.
 * @param {BundleSectionProps} props - 확정한 표본의 수
 * @returns {ReactNode} 단추, 안내, 목록
 */
export function BundleSection({ sampleCount }: BundleSectionProps): ReactNode {
  const { strings, t } = useLocale();
  const { board, noticeCode, create, cancel, remove } = useExportBundles();
  const [isRequesting, setIsRequesting] = useState(false);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const labels = strings.feedback.data.export.bundles;

  if (board === null) {
    return null;
  }

  /** 새 묶음을 만들어 달라고 하고, 답이 올 때까지 단추를 꺼 둡니다. */
  const handleCreate = async (): Promise<void> => {
    setIsRequesting(true);
    await create();
    setIsRequesting(false);
  };

  /** 묶음을 지우고 확인을 기다리던 표시를 거둡니다. */
  const handleRemove = async (exportId: string): Promise<void> => {
    await remove(exportId);
    setConfirmingId(null);
  };

  const canCreate = sampleCount > 0 && !board.isBuilding && !isRequesting;

  return (
    <div className={styles.section}>
      {/* 1) 만들기 */}
      <div className={styles.createRow}>
        <button
          type="button"
          className={styles.primaryButton}
          disabled={!canCreate}
          onClick={() => void handleCreate()}
        >
          {t("feedback.data.export.bundles.create", { version: board.nextVersion })}
        </button>
        <p className={styles.note}>{labels.stays}</p>
      </div>
      {sampleCount === 0 && <p className={styles.note}>{labels.needsSamples}</p>}
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.feedback.data.notices, noticeCode, strings.feedback.data.notices.fallback)}
        </p>
      )}

      {/* 2) 만든 묶음 */}
      <p className={styles.heading}>{labels.title}</p>
      {board.items.length === 0 && <p className={styles.note}>{labels.empty}</p>}
      {board.items.length > 0 && (
        <ul className={styles.list}>
          {board.items.map((bundle) => (
            <BundleRow
              key={bundle.id}
              bundle={bundle}
              isConfirmingDelete={confirmingId === bundle.id}
              onAskDelete={setConfirmingId}
              onCancel={cancel}
              onDelete={handleRemove}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
