/**
 * @file userProfile.test.ts
 * @description 사용자 정보(부르는 이름)를 읽고 다듬는 계산의 단위 테스트입니다.
 * @module features/settings/lib/userProfile.test
 */

import { describe, expect, it } from "vitest";

import {
  parseUserProfile,
  sanitizeUserProfileBody,
  trimCallName,
} from "@/features/settings/lib/userProfile";

describe("parseUserProfile", () => {
  it("백엔드가 준 이름을 읽는다", () => {
    expect(parseUserProfile({ call_name: "태훈 님" })).toEqual({ callName: "태훈 님" });
    expect(parseUserProfile({ call_name: "" })).toEqual({ callName: "" });
  });

  it("모양이 다르면 읽지 않는다", () => {
    expect(parseUserProfile(null)).toBeNull();
    expect(parseUserProfile({ call_name: 3 })).toBeNull();
    expect(parseUserProfile({})).toBeNull();
  });
});

describe("trimCallName", () => {
  it("앞뒤 빈칸을 떼고 이어진 빈칸을 하나로 줄인다", () => {
    expect(trimCallName("  태훈   님 ")).toBe("태훈 님");
    expect(trimCallName("   ")).toBe("");
  });
});

describe("sanitizeUserProfileBody", () => {
  it("이름만 골라 다듬어 넘긴다", () => {
    expect(sanitizeUserProfileBody({ call_name: " 보스 ", other: 1 })).toEqual({
      call_name: "보스",
    });
    expect(sanitizeUserProfileBody({ call_name: "" })).toEqual({ call_name: "" });
  });

  it("글이 아니거나 너무 긴 이름은 받지 않는다", () => {
    expect(sanitizeUserProfileBody({ call_name: 7 })).toBeNull();
    expect(sanitizeUserProfileBody({})).toBeNull();
    expect(sanitizeUserProfileBody({ call_name: "가".repeat(21) })).toBeNull();
  });
});
