/**
 * @file theme.test.ts
 * @description 고른 테마를 화면의 테마로 정하는 계산과 화면 설정을 읽고 거르는 것을 확인합니다.
 * @module common/theme/theme.test
 */

import { describe, expect, it } from "vitest";

import { isMotionChoice, MOTION_CHOICES, resolveMotion } from "@/common/theme/motion";
import { isThemeChoice, resolveTheme } from "@/common/theme/themes";
import { parseUiSettings, sanitizeUiSettingsPatch } from "@/common/theme/uiSettings";

describe("resolveTheme", () => {
  it("어두운 주황과 밝은 파랑은 고른 대로 입힌다", () => {
    expect(resolveTheme("dark", true)).toBe("dark");
    expect(resolveTheme("light", false)).toBe("light");
  });

  it("운영체제를 따르면 그 밝기 설정에 맞춘다", () => {
    expect(resolveTheme("os", true)).toBe("light");
    expect(resolveTheme("os", false)).toBe("dark");
  });
});

describe("isThemeChoice", () => {
  it("고를 수 있는 세 가지만 받는다", () => {
    expect(isThemeChoice("dark")).toBe(true);
    expect(isThemeChoice("os")).toBe(true);
    expect(isThemeChoice("sepia")).toBe(false);
    expect(isThemeChoice(null)).toBe(false);
  });
});

describe("parseUiSettings", () => {
  it("테마, 표시 언어, 움직임 줄이기를 읽는다", () => {
    const data = { theme: "light", locale: "en", motion: "reduced" };

    expect(parseUiSettings(data)).toEqual(data);
  });

  it("모양이 다르거나 모르는 값이면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      "light",
      { theme: "light" },
      { theme: "sepia", locale: "ko", motion: "os" },
      { theme: "dark", locale: "jp", motion: "os" },
      { theme: "dark", locale: "ko" },
      { theme: "dark", locale: "ko", motion: "slow" },
    ];

    for (const data of cases) {
      expect(parseUiSettings(data)).toBeNull();
    }
  });
});

describe("sanitizeUiSettingsPatch", () => {
  it("적은 항목만 고른다", () => {
    expect(sanitizeUiSettingsPatch({ theme: "os" })).toEqual({ theme: "os" });
    expect(sanitizeUiSettingsPatch({ motion: "full" })).toEqual({ motion: "full" });
    expect(sanitizeUiSettingsPatch({ theme: "dark", locale: "en" })).toEqual({
      theme: "dark",
      locale: "en",
    });
  });

  it("모르는 항목이나 값이 하나라도 있으면 받지 않는다", () => {
    expect(sanitizeUiSettingsPatch({ theme: "sepia" })).toBeNull();
    expect(sanitizeUiSettingsPatch({ locale: 3 })).toBeNull();
    expect(sanitizeUiSettingsPatch({ motion: "slow" })).toBeNull();
    expect(sanitizeUiSettingsPatch({ theme: "light", accent: "red" })).toBeNull();
  });

  it("바꿀 것이 없으면 받지 않는다", () => {
    expect(sanitizeUiSettingsPatch({})).toBeNull();
  });
});

describe("resolveMotion", () => {
  it("줄이기와 그대로는 고른 대로 입힌다", () => {
    expect(resolveMotion("reduced", false)).toBe("reduced");
    expect(resolveMotion("full", true)).toBe("full");
  });

  it("운영체제를 따르면 그 설정에 맞춘다", () => {
    expect(resolveMotion("os", true)).toBe("reduced");
    expect(resolveMotion("os", false)).toBe("full");
  });

  it("고를 수 있는 세 가지만 받는다", () => {
    expect(MOTION_CHOICES.every((choice) => isMotionChoice(choice))).toBe(true);
    expect(isMotionChoice("slow")).toBe(false);
    expect(isMotionChoice(undefined)).toBe(false);
  });
});
