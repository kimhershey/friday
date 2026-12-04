/**
 * @file bundleView.ts
 * @description 학습 데이터 묶음의 목록에 보일 모습을 계산합니다: 크기, 줄인 체크섬, 진행 정도, 목록에 끼워 넣기.
 * @module features/feedback/lib/bundleView
 */

import type { BundleBoard, ExportBundle } from "@/features/feedback/types/export";

const BYTES_PER_UNIT = 1024;
const SIZE_UNITS = ["B", "KB", "MB", "GB"] as const;
const SHORT_CHECKSUM_LENGTH = 12;
const PERCENT = 100;

/**
 * 바이트 수를 읽기 쉬운 크기로 적습니다.
 * @param {number} bytes - 크기(바이트)
 * @returns {string} "512B", "1.5KB", "3.2MB" 꼴
 */
export function formatBundleSize(bytes: number): string {
  let value = Math.max(bytes, 0);
  let unitIndex = 0;
  // 다음 단위로 넘길 수 있는 동안 1024로 나눕니다.
  while (value >= BYTES_PER_UNIT && unitIndex < SIZE_UNITS.length - 1) {
    value /= BYTES_PER_UNIT;
    unitIndex += 1;
  }
  const unit = SIZE_UNITS[unitIndex];
  if (unitIndex === 0) {
    return `${value}${unit}`;
  }
  return `${value.toFixed(1)}${unit}`;
}

/**
 * 체크섬의 앞부분만 내줍니다. 전체는 묶음의 설명 파일에 있습니다.
 * @param {string | null} checksum - 묶음 전체의 체크섬
 * @returns {string} 앞 12자. 없으면 빈 글
 */
export function shortChecksum(checksum: string | null): string {
  if (checksum === null) {
    return "";
  }
  return checksum.slice(0, SHORT_CHECKSUM_LENGTH);
}

/**
 * 진행 정도를 0에서 100 사이의 정수로 바꿉니다.
 * @param {number | null} progress - 진행 정도(0~1). 모르면 null
 * @returns {number} 백분율
 */
export function progressPercent(progress: number | null): number {
  if (progress === null) {
    return 0;
  }
  const bounded = Math.min(Math.max(progress, 0), 1);
  return Math.round(bounded * PERCENT);
}

/**
 * 바뀐 묶음 하나를 목록에 끼워 넣습니다. 없던 묶음이면 맨 앞에 더합니다.
 * @param {BundleBoard} board - 지금의 목록
 * @param {ExportBundle} bundle - 새로 만들었거나 바뀐 묶음
 * @returns {BundleBoard} 바뀐 목록
 */
export function withBundle(board: BundleBoard, bundle: ExportBundle): BundleBoard {
  const isKnown = board.items.some((item) => item.id === bundle.id);
  let items = [bundle, ...board.items];
  if (isKnown) {
    items = board.items.map((item) => (item.id === bundle.id ? bundle : item));
  }
  return {
    items,
    nextVersion: Math.max(board.nextVersion, bundle.version + 1),
    isBuilding: items.some((item) => item.status === "building"),
  };
}
