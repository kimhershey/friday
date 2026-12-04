/**
 * @file bundleParse.ts
 * @description 웹 서버가 준 학습 데이터 묶음과 그 목록의 모양을 확인해 읽습니다.
 * @module features/feedback/lib/bundleParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  BUNDLE_STATUSES,
  BUNDLE_STEPS,
  type BundleBoard,
  type BundleFile,
  type BundleStatus,
  type BundleStep,
  type ExportBundle,
} from "@/features/feedback/types/export";

/**
 * 값이 아는 상태인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 묶음의 상태면 true
 */
function isBundleStatus(value: unknown): value is BundleStatus {
  return BUNDLE_STATUSES.some((status) => status === value);
}

/**
 * 단계의 이름을 읽습니다. 모르는 이름은 없는 것으로 봅니다.
 * @param {unknown} value - 단계의 이름
 * @returns {BundleStep | null} 아는 단계. 아니면 null
 */
function parseStep(value: unknown): BundleStep | null {
  return BUNDLE_STEPS.find((step) => step === value) ?? null;
}

/**
 * 글이거나 비어 있는 값을 읽습니다.
 * @param {unknown} value - 읽을 값
 * @returns {string | null} 글이면 그 글, 아니면 null
 */
function textOrNull(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/**
 * 묶음에 든 파일들을 읽습니다.
 * @param {unknown} data - 파일 목록의 JSON
 * @returns {BundleFile[] | null} 읽은 파일들. 모양이 다르면 null
 */
function parseFiles(data: unknown): BundleFile[] | null {
  if (!Array.isArray(data)) {
    return null;
  }
  const files: BundleFile[] = [];
  for (const entry of data) {
    if (!isRecord(entry)) {
      return null;
    }
    const name: unknown = entry.name;
    const sizeBytes: unknown = entry.size_bytes;
    const sha256: unknown = entry.sha256;
    if (typeof name !== "string" || typeof sizeBytes !== "number" || typeof sha256 !== "string") {
      return null;
    }
    files.push({ name, sizeBytes, sha256 });
  }
  return files;
}

/**
 * 묶음 하나를 읽습니다.
 * @param {unknown} data - 묶음의 JSON
 * @returns {ExportBundle | null} 읽은 묶음. 모양이 다르면 null
 */
export function parseExportBundle(data: unknown): ExportBundle | null {
  if (!isRecord(data)) {
    return null;
  }
  const id: unknown = data.id;
  const version: unknown = data.version;
  const status: unknown = data.status;
  const sampleCount: unknown = data.sample_count;
  const maskCount: unknown = data.mask_count;
  const totalBytes: unknown = data.total_bytes;
  const createdAt: unknown = data.created_at;
  const progress: unknown = data.progress;
  const files = parseFiles(data.files);

  if (typeof id !== "string" || typeof version !== "number" || !isBundleStatus(status)) {
    return null;
  }
  if (typeof sampleCount !== "number" || typeof maskCount !== "number") {
    return null;
  }
  if (typeof totalBytes !== "number" || typeof createdAt !== "string" || files === null) {
    return null;
  }
  return {
    id,
    version,
    status,
    sampleCount,
    maskCount,
    files,
    totalBytes,
    checksum: textOrNull(data.checksum),
    errorCode: textOrNull(data.error_code),
    step: parseStep(data.step),
    progress: typeof progress === "number" ? progress : null,
    folder: textOrNull(data.folder),
    createdAt,
    finishedAt: textOrNull(data.finished_at),
  };
}

/**
 * 묶음의 목록을 읽습니다.
 * @param {unknown} data - 목록의 JSON
 * @returns {BundleBoard | null} 읽은 목록. 모양이 다르면 null
 */
export function parseBundleBoard(data: unknown): BundleBoard | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const nextVersion: unknown = data.next_version;
  const isBuilding: unknown = data.is_building;
  if (typeof nextVersion !== "number" || typeof isBuilding !== "boolean") {
    return null;
  }
  const items: ExportBundle[] = [];
  for (const entry of data.items) {
    const bundle = parseExportBundle(entry);
    if (bundle === null) {
      return null;
    }
    items.push(bundle);
  }
  return { items, nextVersion, isBuilding };
}
