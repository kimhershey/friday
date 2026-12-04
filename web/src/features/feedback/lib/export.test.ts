/**
 * @file export.test.ts
 * @description 내보내기 미리 보기와 가릴 문구를 읽고, 화면의 모습을 계산하는 함수를 확인합니다.
 * @module features/feedback/lib/export.test
 */

import { describe, expect, it } from "vitest";

import {
  parseClearedRecords,
  parseExportPreview,
  parseMaskedPhrases,
  parseSensitiveExclusion,
} from "@/features/feedback/lib/exportParse";
import { canAddPhrase, listMaskCounts } from "@/features/feedback/lib/exportView";

const RAW_ITEM = {
  sample_id: "s-1",
  question: [
    { text: "연락처는 ", mask: null },
    { text: "[전화번호 가림]", mask: "phone" },
  ],
  answer: [{ text: "저장했습니다.", mask: null }],
  mask_count: 1,
};

const RAW_PREVIEW = {
  sample_count: 3,
  scanned_count: 3,
  flagged_count: 1,
  mask_total: 1,
  mask_counts: { phrase: 0, secret: 0, email: 0, phone: 1, account: 0, address: 0 },
  items: [RAW_ITEM],
};

describe("parseExportPreview", () => {
  it("수와 가린 글의 토막을 읽는다", () => {
    const preview = parseExportPreview(RAW_PREVIEW);

    expect(preview).toMatchObject({ sampleCount: 3, scannedCount: 3, flaggedCount: 1, maskTotal: 1 });
    expect(preview?.maskCounts.phone).toBe(1);
    expect(preview?.items[0]).toEqual({
      sampleId: "s-1",
      question: [
        { text: "연락처는 ", mask: null },
        { text: "[전화번호 가림]", mask: "phone" },
      ],
      answer: [{ text: "저장했습니다.", mask: null }],
      maskCount: 1,
    });
  });

  it("빠진 종류의 수는 0으로 본다", () => {
    const preview = parseExportPreview({ ...RAW_PREVIEW, mask_counts: { phone: 2 } });

    expect(preview?.maskCounts).toEqual({
      phone: 2,
      address: 0,
      secret: 0,
      email: 0,
      account: 0,
      phrase: 0,
    });
  });

  it.each([
    ["모르는 종류로 가린 토막", { items: [{ ...RAW_ITEM, answer: [{ text: "x", mask: "face" }] }] }],
    ["글이 없는 토막", { items: [{ ...RAW_ITEM, question: [{ mask: null }] }] }],
    ["숫자가 아닌 수", { mask_total: "1" }],
    ["숫자가 아닌 종류의 수", { mask_counts: { phone: "1" } }],
    ["표본이 목록이 아님", { items: null }],
  ])("%s이면 받지 않는다", (_name, overrides) => {
    expect(parseExportPreview({ ...RAW_PREVIEW, ...overrides })).toBeNull();
  });
});

describe("parseMaskedPhrases", () => {
  it("문구의 목록을 읽는다", () => {
    expect(parseMaskedPhrases({ phrases: ["오로라", "홍길동"] })).toEqual(["오로라", "홍길동"]);
    expect(parseMaskedPhrases({ phrases: ["오로라", 3] })).toBeNull();
    expect(parseMaskedPhrases({})).toBeNull();
  });
});

describe("listMaskCounts", () => {
  it("가릴 곳이 있는 종류만 화면의 순서로 고른다", () => {
    const listed = listMaskCounts({
      phrase: 1,
      secret: 4,
      email: 0,
      phone: 2,
      account: 0,
      address: 3,
    });

    expect(listed).toEqual([
      { kind: "phone", count: 2 },
      { kind: "address", count: 3 },
      { kind: "secret", count: 4 },
      { kind: "phrase", count: 1 },
    ]);
  });
});

describe("canAddPhrase", () => {
  it("길이가 맞고 같은 문구가 없을 때만 더할 수 있다", () => {
    expect(canAddPhrase([], " 오로라 ")).toBe(true);
    expect(canAddPhrase([], "가")).toBe(false);
    expect(canAddPhrase([], "   ")).toBe(false);
    expect(canAddPhrase([], "가".repeat(201))).toBe(false);
    expect(canAddPhrase(["오로라"], "오로라 ")).toBe(false);
  });

  it("문구가 한도만큼 차면 더할 수 없다", () => {
    const full = Array.from({ length: 100 }, (_item, index) => `문구 ${index}`);

    expect(canAddPhrase(full, "새 문구")).toBe(false);
  });
});

describe("민감한 도구의 결과와 모은 기록 지우기", () => {
  it("설정에서 민감한 도구의 결과를 빼는 중인지를 읽는다", () => {
    expect(parseSensitiveExclusion({ collection: true, exclude_sensitive_tools: false })).toBe(false);
    expect(parseSensitiveExclusion({ collection: true, exclude_sensitive_tools: true })).toBe(true);
  });

  it("값이 없거나 모양이 다르면 받지 않는다", () => {
    expect(parseSensitiveExclusion({ collection: true })).toBeNull();
    expect(parseSensitiveExclusion({ exclude_sensitive_tools: "yes" })).toBeNull();
    expect(parseSensitiveExclusion(null)).toBeNull();
  });

  it("지운 수를 읽는다", () => {
    expect(parseClearedRecords({ samples: 3, feedback: 4, inputs: 2 })).toEqual({
      samples: 3,
      feedback: 4,
      inputs: 2,
    });
  });

  it("지운 수 가운데 하나라도 숫자가 아니면 받지 않는다", () => {
    expect(parseClearedRecords({ samples: 3, feedback: "4", inputs: 2 })).toBeNull();
    expect(parseClearedRecords({ samples: 3, feedback: 4 })).toBeNull();
    expect(parseClearedRecords([])).toBeNull();
  });
});
