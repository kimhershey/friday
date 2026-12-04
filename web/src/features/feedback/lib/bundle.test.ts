/**
 * @file bundle.test.ts
 * @description 학습 데이터 묶음과 그 목록을 읽고, 목록에 보일 모습을 계산하는 함수를 확인합니다.
 * @module features/feedback/lib/bundle.test
 */

import { describe, expect, it } from "vitest";

import { parseBundleBoard, parseExportBundle } from "@/features/feedback/lib/bundleParse";
import {
  formatBundleSize,
  progressPercent,
  shortChecksum,
  withBundle,
} from "@/features/feedback/lib/bundleView";
import type { BundleBoard, ExportBundle } from "@/features/feedback/types/export";

const RAW_READY = {
  id: "e-1",
  version: 4,
  status: "ready",
  sample_count: 214,
  mask_count: 9,
  files: [{ name: "traces.db", size_bytes: 2048, sha256: "a".repeat(64) }],
  total_bytes: 2048,
  checksum: "c".repeat(64),
  error_code: null,
  step: null,
  progress: null,
  folder: "D:\\friday\\data\\exports\\v0004",
  created_at: "2026-12-04T01:00:00Z",
  finished_at: "2026-12-04T01:00:05Z",
};

const RAW_BUILDING = {
  ...RAW_READY,
  id: "e-2",
  version: 5,
  status: "building",
  sample_count: 0,
  mask_count: 0,
  files: [],
  total_bytes: 0,
  checksum: null,
  step: "collect",
  progress: 0.4,
  folder: null,
  finished_at: null,
};

/**
 * 읽은 묶음을 돌려줍니다. 읽지 못하면 테스트를 멈춥니다.
 * @param {unknown} raw - 묶음의 JSON
 * @returns {ExportBundle} 읽은 묶음
 */
function parsed(raw: unknown): ExportBundle {
  const bundle = parseExportBundle(raw);
  if (bundle === null) {
    throw new Error("bundle did not parse");
  }
  return bundle;
}

describe("parseExportBundle", () => {
  it("다 만든 묶음의 수, 파일, 폴더를 읽는다", () => {
    expect(parseExportBundle(RAW_READY)).toEqual({
      id: "e-1",
      version: 4,
      status: "ready",
      sampleCount: 214,
      maskCount: 9,
      files: [{ name: "traces.db", sizeBytes: 2048, sha256: "a".repeat(64) }],
      totalBytes: 2048,
      checksum: "c".repeat(64),
      errorCode: null,
      step: null,
      progress: null,
      folder: "D:\\friday\\data\\exports\\v0004",
      createdAt: "2026-12-04T01:00:00Z",
      finishedAt: "2026-12-04T01:00:05Z",
    });
  });

  it("만드는 중인 묶음의 단계와 진행을 읽는다", () => {
    expect(parseExportBundle(RAW_BUILDING)).toMatchObject({
      status: "building",
      step: "collect",
      progress: 0.4,
      checksum: null,
    });
  });

  it("모르는 단계는 없는 것으로 본다", () => {
    expect(parseExportBundle({ ...RAW_BUILDING, step: "polish" })?.step).toBeNull();
  });

  it("모르는 상태나 빠진 값은 받지 않는다", () => {
    expect(parseExportBundle({ ...RAW_READY, status: "archived" })).toBeNull();
    expect(parseExportBundle({ ...RAW_READY, files: [{ name: "traces.db" }] })).toBeNull();
    expect(parseExportBundle({ ...RAW_READY, version: "4" })).toBeNull();
    expect(parseExportBundle(null)).toBeNull();
  });
});

describe("parseBundleBoard", () => {
  it("목록과 다음 버전을 읽는다", () => {
    const board = parseBundleBoard({
      items: [RAW_BUILDING, RAW_READY],
      next_version: 6,
      is_building: true,
    });

    expect(board?.items.map((item) => item.version)).toEqual([5, 4]);
    expect(board).toMatchObject({ nextVersion: 6, isBuilding: true });
  });

  it("묶음 하나라도 모양이 다르면 받지 않는다", () => {
    expect(parseBundleBoard({ items: [{}], next_version: 1, is_building: false })).toBeNull();
    expect(parseBundleBoard({ items: [], next_version: 1 })).toBeNull();
  });
});

describe("formatBundleSize", () => {
  it("크기에 맞는 단위로 적는다", () => {
    expect(formatBundleSize(0)).toBe("0B");
    expect(formatBundleSize(512)).toBe("512B");
    expect(formatBundleSize(1536)).toBe("1.5KB");
    expect(formatBundleSize(3.2 * 1024 * 1024)).toBe("3.2MB");
    expect(formatBundleSize(5 * 1024 * 1024 * 1024 * 1024)).toBe("5120.0GB");
  });
});

describe("shortChecksum", () => {
  it("앞 12자만 내주고, 없으면 빈 글이다", () => {
    expect(shortChecksum("0123456789abcdef")).toBe("0123456789ab");
    expect(shortChecksum(null)).toBe("");
  });
});

describe("progressPercent", () => {
  it("0에서 100 사이의 정수로 바꾼다", () => {
    expect(progressPercent(0.404)).toBe(40);
    expect(progressPercent(null)).toBe(0);
    expect(progressPercent(1.7)).toBe(100);
    expect(progressPercent(-1)).toBe(0);
  });
});

describe("withBundle", () => {
  const board: BundleBoard = { items: [parsed(RAW_READY)], nextVersion: 5, isBuilding: false };

  it("새 묶음은 맨 앞에 더하고 다음 버전을 올린다", () => {
    const next = withBundle(board, parsed(RAW_BUILDING));

    expect(next.items.map((item) => item.version)).toEqual([5, 4]);
    expect(next).toMatchObject({ nextVersion: 6, isBuilding: true });
  });

  it("아는 묶음은 제자리에서 바꾼다", () => {
    const building = withBundle(board, parsed(RAW_BUILDING));
    const failed = { ...parsed(RAW_BUILDING), status: "failed" as const };

    const next = withBundle(building, failed);

    expect(next.items.map((item) => item.status)).toEqual(["failed", "ready"]);
    expect(next).toMatchObject({ nextVersion: 6, isBuilding: false });
  });
});
