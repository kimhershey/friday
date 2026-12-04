/**
 * @file ExportPanel.tsx
 * @description 학습 데이터 창(FW-08)의 내보내기 탭 — 확정한 표본에서 가릴 곳을 미리 보이고, 표본을 빼거나 가릴 문구를 등록하고, 묶음을 만들고, 모은 기록을 지웁니다(TR-06, TR-12, TR-13).
 * @module features/feedback/components/export-panel/ExportPanel
 */

"use client";

import type { ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { BundleSection } from "@/features/feedback/components/export-panel/BundleSection";
import { CollectedRecords } from "@/features/feedback/components/export-panel/CollectedRecords";
import { MaskedPhrases } from "@/features/feedback/components/export-panel/MaskedPhrases";
import { MaskedText } from "@/features/feedback/components/export-panel/MaskedText";
import { useExportPreview } from "@/features/feedback/hooks/useExportPreview";
import { listMaskCounts } from "@/features/feedback/lib/exportView";
import { formatSampleCount } from "@/features/feedback/lib/sampleView";
import type { DecideSample } from "@/features/feedback/types/sample";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ExportPanel.module.css";

type ExportPanelProps = {
  /** 표본에 결정을 내리는 동작. 미리 보기에서 표본을 뺄 때 씁니다. */
  onDecide: DecideSample;
  /** 탭에 보이는 표본의 수를 다시 가져옵니다. 모은 기록을 지운 뒤에 부릅니다. */
  onSamplesChanged: () => Promise<void>;
};

/**
 * 내보내기 탭의 내용을 그립니다.
 * @param {ExportPanelProps} props - 표본에 결정을 내리는 동작과 표본의 수를 다시 가져오는 동작
 * @returns {ReactNode} 요약, 미리 보기, 묶음, 가릴 문구, 모은 기록
 */
export function ExportPanel({ onDecide, onSamplesChanged }: ExportPanelProps): ReactNode {
  const { strings, t, locale } = useLocale();
  const { preview, phrases, noticeCode, refresh, addPhrase, removePhrase } = useExportPreview();
  const labels = strings.feedback.data.export;

  /** 표본 하나를 묶음에서 빼고 다시 검사합니다. */
  const exclude = async (sampleId: string): Promise<void> => {
    await onDecide(sampleId, { status: "excluded" });
    await refresh();
  };

  /** 모은 기록을 지운 뒤에 탭의 수와 미리 보기를 다시 가져옵니다. */
  const reloadAfterClear = async (): Promise<void> => {
    await Promise.all([onSamplesChanged(), refresh()]);
  };

  if (preview === null) {
    return (
      <div>
        {noticeCode === null && <p className={styles.note}>{strings.feedback.data.loading}</p>}
        {noticeCode !== null && (
          <p className={styles.notice} role="alert">
            {pickLabel(strings.feedback.data.notices, noticeCode, strings.feedback.data.notices.fallback)}
          </p>
        )}
      </div>
    );
  }

  const kindLine = listMaskCounts(preview.maskCounts)
    .map(({ kind, count }) =>
      t("feedback.data.export.summary.kind", {
        name: labels.kinds[kind],
        count: formatSampleCount(count, locale),
      }),
    )
    .join(" · ");
  const isPartial = preview.scannedCount < preview.sampleCount;
  const hiddenCount = preview.flaggedCount - preview.items.length;

  return (
    <div>
      {/* 1) 요약: 확정한 표본의 수와 가릴 곳의 수 */}
      <div className={styles.card}>
        <div className={styles.cardRow}>
          <span>
            {t("feedback.data.export.summary.samples", {
              count: formatSampleCount(preview.sampleCount, locale),
            })}
          </span>
          <span className={preview.maskTotal > 0 ? styles.warn : styles.muted}>
            {t("feedback.data.export.summary.masks", {
              count: formatSampleCount(preview.maskTotal, locale),
            })}
          </span>
        </div>
        {kindLine !== "" && <p className={styles.kinds}>{kindLine}</p>}
        {isPartial && (
          <p className={styles.kinds}>
            {t("feedback.data.export.summary.partial", {
              count: formatSampleCount(preview.scannedCount, locale),
            })}
          </p>
        )}
      </div>

      {/* 2) 미리 보기: 가릴 곳이 있는 표본 */}
      <p className={styles.heading}>{labels.preview.title}</p>
      {preview.items.length === 0 && <p className={styles.note}>{labels.preview.empty}</p>}
      {preview.items.length > 0 && (
        <ul className={styles.list}>
          {preview.items.map((item) => (
            <li key={item.sampleId} className={styles.item}>
              <div className={styles.lines}>
                <MaskedText speaker={labels.preview.me} segments={item.question} />
                <MaskedText speaker={labels.preview.friday} segments={item.answer} />
              </div>
              <button
                type="button"
                className={styles.quietButton}
                onClick={() => void exclude(item.sampleId)}
              >
                {labels.preview.exclude}
              </button>
            </li>
          ))}
        </ul>
      )}
      {hiddenCount > 0 && (
        <p className={styles.note}>
          {t("feedback.data.export.preview.more", {
            total: formatSampleCount(preview.flaggedCount, locale),
            shown: formatSampleCount(preview.items.length, locale),
          })}
        </p>
      )}

      {/* 3) 묶음 만들기와 만든 묶음 */}
      <BundleSection sampleCount={preview.sampleCount} />

      {/* 4) 가릴 문구 */}
      {phrases !== null && (
        <MaskedPhrases phrases={phrases} onAdd={addPhrase} onRemove={removePhrase} />
      )}

      {/* 5) 민감한 도구의 결과와 모은 기록 지우기 */}
      <CollectedRecords onCleared={reloadAfterClear} />
      {noticeCode !== null && (
        <p className={styles.notice} role="alert">
          {pickLabel(strings.feedback.data.notices, noticeCode, strings.feedback.data.notices.fallback)}
        </p>
      )}
    </div>
  );
}
