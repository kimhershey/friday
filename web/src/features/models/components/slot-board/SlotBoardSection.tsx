/**
 * @file SlotBoardSection.tsx
 * @description 모델 창(FW-01)의 자리 배정 탭 — 운영 모드(일반, 양보)마다 자리에 넣을 모델을 고르고 GPU 메모리 예산 안에서 저장합니다.
 * @module features/models/components/slot-board/SlotBoardSection
 */

"use client";

import { useId, useState, type CSSProperties, type ReactNode } from "react";

import { pickLabel } from "@/common/lib/pickLabel";
import { SAVED_NOTICE_CODE, useSlotBoard, type SlotNotice } from "@/features/models/hooks/useSlotBoard";
import {
  baseOf,
  budgetPercent,
  candidatesFor,
  formatGigabytes,
} from "@/features/models/lib/modelsView";
import type { ModelItem, SlotBoard, SlotRow } from "@/features/models/types/models";
import { useLocale } from "@/i18n/useLocale";

import styles from "./SlotBoardSection.module.css";

/** 자리를 배정할 수 있는 운영 모드. 최소 모드는 GPU에 아무것도 올리지 않으므로 배정이 없습니다. */
const BOARD_MODES = ["normal", "yield"] as const;

type BoardMode = (typeof BOARD_MODES)[number];
const BUDGET_EXCEEDED_CODE = "gpu_budget_exceeded";
/** 고른 모델이 없다는 뜻으로 select에 쓰는 값. */
const EMPTY_VALUE = "";

type SlotBoardSectionProps = {
  /** 등록부의 모델. 자리에 꽂을 수 있는 모델을 여기서 고릅니다. */
  models: readonly ModelItem[];
};

type GpuCardProps = {
  board: SlotBoard;
};

type SlotRowItemProps = {
  slot: SlotRow;
  models: readonly ModelItem[];
  /** 지금 고른 모델 */
  selectedId: string | null;
  onChange: (slotName: string, modelId: string | null) => void;
};

/**
 * GPU 메모리 예산과 지금 조합이 쓰는 양을 그립니다.
 * @param {GpuCardProps} props - 자리 배정 묶음
 * @returns {ReactNode} GPU 메모리 카드
 */
function GpuCard({ board }: GpuCardProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.models.slots;
  const barStyle: CSSProperties = { width: `${budgetPercent(board)}%` };
  const barClassName = board.isWithinBudget ? styles.barFill : `${styles.barFill} ${styles.barOver}`;

  // 예산 안이면 남은 양을, 넘으면 넘는 양을 알립니다.
  let balanceText = t("models.slots.remaining", { remaining: formatGigabytes(board.remainingMb) });
  let balanceClassName = styles.balanceOk;
  if (!board.isWithinBudget) {
    balanceText = t("models.slots.over", { over: formatGigabytes(board.overMb) });
    balanceClassName = styles.balanceOver;
  }

  return (
    <div className={styles.gpuCard}>
      <div className={styles.gpuHeader}>
        <span className={styles.gpuTitle}>{labels.gpuTitle}</span>
        <span className={styles.muted}>
          {t("models.slots.gpuBudget", {
            total: formatGigabytes(board.totalMb),
            budget: formatGigabytes(board.budgetMb),
          })}
        </span>
      </div>
      <div
        className={styles.bar}
        role="progressbar"
        aria-label={labels.barLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={budgetPercent(board)}
      >
        <div className={barClassName} style={barStyle} />
      </div>
      <div className={styles.gpuFooter}>
        <span>{t("models.slots.used", { used: formatGigabytes(board.usedMb) })}</span>
        <span className={balanceClassName}>{balanceText}</span>
      </div>
    </div>
  );
}

/**
 * 자리 하나의 줄(이름, 모델 고르기, 메모리)을 그립니다.
 * @param {SlotRowItemProps} props - 자리, 고를 수 있는 모델, 고른 모델, 바꾸기
 * @returns {ReactNode} 자리 한 줄
 */
function SlotRowItem({ slot, models, selectedId, onChange }: SlotRowItemProps): ReactNode {
  const { strings, t } = useLocale();
  const labels = strings.models.slots;
  const slotLabel = pickLabel(labels.names, slot.name, slot.name);
  const candidates = candidatesFor(slot, models);

  // 비워 두면 다른 자리의 모델을 함께 쓰는 자리는 그 사실을 빈 칸의 글로 알립니다.
  let emptyLabel: string = labels.empty;
  if (slot.sharesWith !== null) {
    const sharedLabel = pickLabel(labels.names, slot.sharesWith, slot.sharesWith);
    emptyLabel = t("models.slots.shared", { slot: sharedLabel });
  }

  /** 고르기 칸에 적을 모델의 이름. 어댑터는 함께 올리는 바탕 모델을 앞에 적습니다. */
  const optionLabel = (model: ModelItem): string => {
    const base = baseOf(model, models);
    if (base === null) {
      return model.name;
    }
    return t("models.slots.withAdapter", { base: base.name, adapter: model.name });
  };

  // 메모리 칸: GPU를 쓰지 않는 자리는 CPU, 더 쓰는 메모리가 없으면 줄표.
  let memoryText = t("models.slots.memory", { memory: formatGigabytes(slot.memoryMb) });
  if (!slot.usesGpu) {
    memoryText = labels.cpu;
  } else if (slot.memoryMb === 0) {
    memoryText = labels.noMemory;
  }

  return (
    <li className={styles.row}>
      <div>
        <div>{slotLabel}</div>
        <div className={styles.slotCode}>{slot.name}</div>
      </div>
      <select
        className={styles.select}
        aria-label={t("models.slots.selectLabel", { slot: slotLabel })}
        value={selectedId ?? EMPTY_VALUE}
        onChange={(event) => {
          const value = event.target.value;
          onChange(slot.name, value === EMPTY_VALUE ? null : value);
        }}
      >
        <option value={EMPTY_VALUE}>{emptyLabel}</option>
        {candidates.map((model) => (
          <option key={model.id} value={model.id}>
            {optionLabel(model)}
          </option>
        ))}
      </select>
      <div className={styles.memory}>{memoryText}</div>
    </li>
  );
}

/**
 * 자리 배정 탭을 그립니다.
 * @param {SlotBoardSectionProps} props - 등록부의 모델
 * @returns {ReactNode} 자리 배정 탭
 */
export function SlotBoardSection({ models }: SlotBoardSectionProps): ReactNode {
  const { strings, t } = useLocale();
  const [mode, setMode] = useState<BoardMode>("normal");
  const { board, assignments, isDirty, isSaving, notice, change, save, revert } =
    useSlotBoard(mode);
  const modeSelectId = useId();
  const labels = strings.models.slots;

  /** 안내의 코드를 문구로 바꿉니다. 예산을 넘은 경우에는 넘는 양을 함께 적습니다. */
  const noticeText = (current: SlotNotice): string => {
    const overMb = current.data?.over_mb;
    if (current.code === BUDGET_EXCEEDED_CODE && typeof overMb === "number") {
      return t("models.slots.over", { over: formatGigabytes(overMb) });
    }
    return pickLabel(strings.models.notices, current.code, strings.models.notices.fallback);
  };

  if (board === null) {
    const text = notice === null ? strings.models.loading : noticeText(notice);
    return <p className={styles.muted}>{text}</p>;
  }

  const canSave = isDirty && !isSaving && board.isWithinBudget;
  const isSavedNotice = notice?.code === SAVED_NOTICE_CODE;

  return (
    <div>
      <div className={styles.modeLine}>
        <label className={styles.modeLabel} htmlFor={modeSelectId}>
          {labels.mode}
        </label>
        {/* 고치던 것이 있으면 저장하거나 되돌린 뒤에 모드를 바꿉니다. */}
        <select
          id={modeSelectId}
          className={styles.select}
          value={mode}
          disabled={isDirty || isSaving}
          onChange={(event) => setMode(event.target.value as BoardMode)}
        >
          {BOARD_MODES.map((boardMode) => (
            <option key={boardMode} value={boardMode}>
              {strings.hud.system.mode[boardMode]}
            </option>
          ))}
        </select>
      </div>
      {mode === "yield" && <p className={styles.modeNote}>{labels.yieldNote}</p>}
      <GpuCard board={board} />
      <div className={styles.columns} aria-hidden="true">
        <span>{labels.columns.slot}</span>
        <span>{labels.columns.model}</span>
        <span className={styles.memory}>{labels.columns.memory}</span>
      </div>
      <ul className={styles.rows}>
        {board.slots.map((slot) => (
          <SlotRowItem
            key={slot.name}
            slot={slot}
            models={models}
            selectedId={assignments[slot.name] ?? null}
            onChange={change}
          />
        ))}
      </ul>
      <p className={styles.note}>{labels.note}</p>
      {notice !== null && (
        <p className={isSavedNotice ? styles.saved : styles.notice} role="status">
          {noticeText(notice)}
        </p>
      )}
      <div className={styles.actions}>
        <button type="button" className={styles.primaryButton} disabled={!canSave} onClick={() => void save()}>
          {isSaving ? labels.saving : labels.save}
        </button>
        <button type="button" className={styles.button} disabled={!isDirty || isSaving} onClick={revert}>
          {labels.revert}
        </button>
      </div>
    </div>
  );
}
