/**
 * @file common.test.ts
 * @description 오류 응답 읽기(apiError)와 코드별 문구 고르기(pickLabel)를 확인합니다.
 * @module common/lib/common.test
 */

import { describe, expect, it } from "vitest";

import { parseApiError } from "@/common/lib/apiError";
import { pickLabel } from "@/common/lib/pickLabel";

describe("parseApiError", () => {
  it("오류의 코드, 설명, 딸린 값을 읽는다", () => {
    const body = {
      error: { code: "gpu_budget_exceeded", detail: "넘음", data: { over_mb: 1200, note: "x", nested: {} } },
    };

    expect(parseApiError(body)).toEqual({
      code: "gpu_budget_exceeded",
      detail: "넘음",
      data: { over_mb: 1200, note: "x" },
    });
  });

  it("오류의 모양이 아니면 null", () => {
    expect(parseApiError({ error: { code: 1, detail: "x" } })).toBeNull();
    expect(parseApiError({ detail: "x" })).toBeNull();
    expect(parseApiError(null)).toBeNull();
    expect(parseApiError([])).toBeNull();
  });
});

describe("pickLabel", () => {
  const labels = { slot_empty: "자리가 비었습니다", nested: { a: "b" } };

  it("코드에 맞는 문구를 고르고, 없으면 대신할 문구를 쓴다", () => {
    expect(pickLabel(labels, "slot_empty", "기본")).toBe("자리가 비었습니다");
    expect(pickLabel(labels, "unknown", "기본")).toBe("기본");
  });

  it("객체가 물려받은 이름이나 글이 아닌 값은 고르지 않는다", () => {
    expect(pickLabel(labels, "toString", "기본")).toBe("기본");
    expect(pickLabel(labels, "nested", "기본")).toBe("기본");
  });
});
