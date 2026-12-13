/**
 * @file ModelList.tsx
 * @description 모델 창(FW-01)의 가져온 모델 목록 — 상태를 보이고 취소, 보관, 되살리기, 지우기를 합니다.
 * @module features/models/components/model-list/ModelList
 *
 * 가져오기 취소와 지우기는 되돌릴 수 없으므로 한 번 더 눌러 확인합니다.
 */

"use client";

import { useState, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { baseOf, formatFileSize, isImporting } from "@/features/models/lib/modelsView";
import type { ModelAction, ModelItem } from "@/features/models/types/models";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ModelList.module.css";

type ModelListProps = {
  models: readonly ModelItem[];
  onAction: (modelId: string, action: ModelAction) => Promise<void>;
  onDelete: (modelId: string) => Promise<void>;
};

type ModelRowProps = {
  model: ModelItem;
  /** 어댑터일 때, 함께 올리는 바탕 모델의 이름. 없으면 null */
  baseName: string | null;
  /** 지우기를 한 번 눌러 확인을 기다리는 중인지 */
  isConfirmingDelete: boolean;
  onAskDelete: (modelId: string | null) => void;
  onAction: (modelId: string, action: ModelAction) => Promise<void>;
  onDelete: (modelId: string) => Promise<void>;
};

type StatusView = {
  text: string;
  className: string;
};

/**
 * 모델 한 줄(이름, 형식, 크기, 상태)과 그 모델에 할 수 있는 동작을 그립니다.
 * @param {ModelRowProps} props - 모델, 지우기 확인 상태, 동작
 * @returns {ReactNode} 모델 한 줄
 */
function ModelRow({
  model,
  baseName,
  isConfirmingDelete,
  onAskDelete,
  onAction,
  onDelete,
}: ModelRowProps): ReactNode {
  const { strings, t } = useLocale();
  // 가져오기 취소를 한 번 눌러 확인을 기다리는 중인지.
  const [isConfirmingCancel, setIsConfirmingCancel] = useState(false);
  const labels = strings.models.imported;
  const isBusy = isImporting(model);
  const isCancelling = model.importProgress?.cancelRequested === true;
  const canDelete = !isBusy && !model.isInUse;
  const asksCancelConfirm = isBusy && isConfirmingCancel && !isCancelling;

  /** 확인까지 눌렀을 때 가져오기를 취소하고 확인 상태를 풉니다. */
  const confirmCancel = (): void => {
    setIsConfirmingCancel(false);
    void onAction(model.id, "cancel-import");
  };

  /** 상태 칸의 글과 색을 정합니다. 검증 중이면 지금 단계를 함께 적습니다. */
  const statusView = (): StatusView => {
    if (isCancelling) {
      return { text: labels.statuses.cancelling, className: styles.statusBusy };
    }
    const progress = model.importProgress;
    if (isBusy && progress !== null && progress.stepNumber > 0) {
      const text = t("models.imported.statuses.step", {
        step: progress.stepNumber,
        count: progress.stepCount,
      });
      return { text, className: styles.statusBusy };
    }
    const text = pickLabel(labels.statuses, model.status, model.status);
    if (model.status === "available") {
      return { text, className: styles.statusOk };
    }
    if (model.status === "failed") {
      return { text, className: styles.statusFailed };
    }
    if (model.status === "archived") {
      return { text, className: styles.statusMuted };
    }
    return { text, className: styles.statusBusy };
  };

  const status = statusView();
  const failureText =
    model.status === "failed" && model.statusDetail !== null
      ? pickLabel(labels.failures, model.statusDetail, labels.failures.fallback)
      : null;

  return (
    <li className={styles.item}>
      <div className={styles.row}>
        <div className={styles.name}>
          <span>{model.name}</span>
          {model.quantization !== null && <span className={styles.quantization}>{model.quantization}</span>}
        </div>
        <span className={styles.format}>{model.modelFormat}</span>
        <span className={styles.size}>{formatFileSize(model.sizeBytes)}</span>
        <span className={status.className}>{status.text}</span>
      </div>
      {baseName !== null && (
        <p className={styles.base}>{t("models.imported.base", { base: baseName })}</p>
      )}
      {failureText !== null && <p className={styles.failure}>{failureText}</p>}
      <div className={styles.actions}>
        {model.isInUse && <span className={styles.hint}>{labels.inUse}</span>}
        {isBusy && !asksCancelConfirm && (
          <button
            type="button"
            className={styles.button}
            disabled={isCancelling}
            onClick={() => setIsConfirmingCancel(true)}
          >
            {labels.actions.cancel}
          </button>
        )}
        {asksCancelConfirm && (
          <>
            <button type="button" className={styles.dangerButton} onClick={confirmCancel}>
              {labels.actions.confirmCancel}
            </button>
            <button
              type="button"
              className={styles.button}
              onClick={() => setIsConfirmingCancel(false)}
            >
              {labels.actions.keepImporting}
            </button>
          </>
        )}
        {model.status === "available" && (
          <button
            type="button"
            className={styles.button}
            disabled={model.isInUse}
            onClick={() => void onAction(model.id, "archive")}
          >
            {labels.actions.archive}
          </button>
        )}
        {model.status === "archived" && (
          <button type="button" className={styles.button} onClick={() => void onAction(model.id, "restore")}>
            {labels.actions.restore}
          </button>
        )}
        {canDelete && !isConfirmingDelete && (
          <button type="button" className={styles.button} onClick={() => onAskDelete(model.id)}>
            {labels.actions.delete}
          </button>
        )}
        {canDelete && isConfirmingDelete && (
          <>
            <button type="button" className={styles.dangerButton} onClick={() => void onDelete(model.id)}>
              {labels.actions.confirmDelete}
            </button>
            <button type="button" className={styles.button} onClick={() => onAskDelete(null)}>
              {labels.actions.keep}
            </button>
          </>
        )}
      </div>
    </li>
  );
}

/**
 * 가져온 모델의 목록을 그립니다.
 * @param {ModelListProps} props - 모델과 동작
 * @returns {ReactNode} 모델 목록
 */
export function ModelList({ models, onAction, onDelete }: ModelListProps): ReactNode {
  const { strings } = useLocale();
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const labels = strings.models.imported;

  /** 지우고 나면 확인 상태를 풉니다. */
  const handleDelete = async (modelId: string): Promise<void> => {
    setConfirmingId(null);
    await onDelete(modelId);
  };

  if (models.length === 0) {
    return <p className={styles.empty}>{labels.empty}</p>;
  }

  return (
    <div>
      <div className={styles.columns} aria-hidden="true">
        <span>{labels.columns.name}</span>
        <span>{labels.columns.format}</span>
        <span className={styles.size}>{labels.columns.size}</span>
        <span>{labels.columns.status}</span>
      </div>
      <ul className={styles.list}>
        {models.map((model) => (
          <ModelRow
            key={model.id}
            model={model}
            baseName={baseOf(model, models)?.name ?? null}
            isConfirmingDelete={confirmingId === model.id}
            onAskDelete={setConfirmingId}
            onAction={onAction}
            onDelete={handleDelete}
          />
        ))}
      </ul>
    </div>
  );
}
