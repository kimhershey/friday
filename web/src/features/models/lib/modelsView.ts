/**
 * @file modelsView.ts
 * @description 모델 창이 보여 줄 값(크기, 메모리, 형식, 고를 수 있는 모델)을 계산합니다.
 * @module features/models/lib/modelsView
 */

import {
  MODEL_FORMATS,
  type ModelFormat,
  type ModelItem,
  type SlotAssignments,
  type SlotBoard,
  type SlotRow,
} from "@/features/models/types/models";

const BYTES_PER_MB = 1024 * 1024;
const MB_PER_GB = 1024;
const PERCENT = 100;

/**
 * MB 값을 GB로 적습니다. 소수 한 자리까지 적고, 0은 "0"으로 적습니다.
 * @param {number} megabytes - MB 값
 * @returns {string} "19.0" 같은 GB 값(단위 없음)
 */
export function formatGigabytes(megabytes: number): string {
  if (megabytes === 0) {
    return "0";
  }
  return (megabytes / MB_PER_GB).toFixed(1);
}

/**
 * 파일 크기를 사람이 읽는 크기로 적습니다.
 * @param {number | null} bytes - 크기(바이트). 모르면 null
 * @returns {string} "18.4GB", "420MB" 꼴. 모르면 "-"
 */
export function formatFileSize(bytes: number | null): string {
  if (bytes === null) {
    return "-";
  }
  const megabytes = bytes / BYTES_PER_MB;
  if (megabytes < MB_PER_GB / 10) {
    return `${Math.max(Math.round(megabytes), 1)}MB`;
  }
  return `${(megabytes / MB_PER_GB).toFixed(1)}GB`;
}

/**
 * 예산 가운데 쓴 양을 막대의 너비(퍼센트)로 바꿉니다.
 * @param {SlotBoard} board - 자리 배정 묶음
 * @returns {number} 0~100
 */
export function budgetPercent(board: SlotBoard): number {
  if (board.budgetMb <= 0) {
    return board.usedMb > 0 ? PERCENT : 0;
  }
  return Math.min(Math.round((board.usedMb / board.budgetMb) * PERCENT), PERCENT);
}

/**
 * 자리에 꽂을 수 있는 모델을 고릅니다. 사용 가능한 모델 가운데 종류가 맞는 것만 남깁니다.
 * @param {SlotRow} slot - 자리
 * @param {readonly ModelItem[]} models - 등록부의 모델
 * @returns {ModelItem[]} 이 자리에 꽂을 수 있는 모델
 */
export function candidatesFor(slot: SlotRow, models: readonly ModelItem[]): ModelItem[] {
  return models.filter((model) => model.status === "available" && slot.kinds.includes(model.kind));
}

/**
 * 자리 배정 묶음에서 자리마다 직접 꽂은 모델을 꺼냅니다.
 * @param {SlotBoard} board - 자리 배정 묶음
 * @returns {SlotAssignments} 자리 이름과 모델 번호
 */
export function assignmentsOf(board: SlotBoard): SlotAssignments {
  const assignments: Record<string, string | null> = {};
  for (const slot of board.slots) {
    assignments[slot.name] = slot.modelId;
  }
  return assignments;
}

/**
 * 두 배정이 같은지 확인합니다.
 * @param {SlotAssignments} left - 한쪽 배정
 * @param {SlotAssignments} right - 다른 쪽 배정
 * @returns {boolean} 모든 자리의 모델이 같으면 true
 */
export function isSameAssignments(left: SlotAssignments, right: SlotAssignments): boolean {
  const names = new Set([...Object.keys(left), ...Object.keys(right)]);
  for (const name of names) {
    if ((left[name] ?? null) !== (right[name] ?? null)) {
      return false;
    }
  }
  return true;
}

/**
 * 파일 이름의 확장자로 모델 파일의 형식을 정합니다.
 * @param {string} fileName - 파일 이름
 * @returns {ModelFormat | null} 형식. 받지 않는 확장자면 null
 */
export function formatOfFile(fileName: string): ModelFormat | null {
  const extension = fileName.slice(fileName.lastIndexOf(".") + 1).toLowerCase();
  return MODEL_FORMATS.find((format) => format === extension) ?? null;
}

/**
 * 파일 이름에서 확장자를 뺀 이름을 꺼냅니다. 모델 이름의 처음 값으로 씁니다.
 * @param {string} fileName - 파일 이름
 * @returns {string} 확장자를 뺀 이름
 */
export function baseNameOfFile(fileName: string): string {
  const dotIndex = fileName.lastIndexOf(".");
  if (dotIndex <= 0) {
    return fileName;
  }
  return fileName.slice(0, dotIndex);
}

/**
 * 모델이 가져오는 중(받는 중이거나 검증 중)인지 확인합니다.
 * @param {ModelItem} model - 모델
 * @returns {boolean} 가져오는 중이면 true
 */
export function isImporting(model: ModelItem): boolean {
  return model.status === "importing" || model.status === "verifying";
}
