/**
 * @file theme.test.ts
 * @description 고른 테마를 화면의 테마로 정하는 계산, 막의 투명도의 계산, 화면 설정을 읽고 거르는 것을 확인합니다.
 * @module common/theme/theme.test
 */

import { describe, expect, it } from "vitest";

import { isMotionChoice, MOTION_CHOICES, resolveMotion } from "@/common/theme/motion";
import { effectivePanelOpacity, isPanelOpacity, toPanelAlpha } from "@/common/theme/panelOpacity";
import { isThemeChoice, resolveTheme } from "@/common/theme/themes";
import {
  parseUiSettings,
  sanitizeUiSettingsPatch,
  toUiSettingsBody,
} from "@/common/theme/uiSettings";
import {
  DEFAULT_VEIL,
  isVeilPercent,
  parseVeil,
  sanitizeVeilPatch,
  toVeilAlpha,
} from "@/common/theme/veil";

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
  it("테마, 표시 언어, 움직임 줄이기, 막의 투명도를 읽는다", () => {
    const data = {
      theme: "light",
      locale: "en",
      motion: "reduced",
      veil: { minimized: 65, maximized: 100 },
    };

    // 판의 바탕 진하기를 고른 적이 없으면(없거나 null) 테마의 값을 따르도록 비워 둡니다.
    expect(parseUiSettings(data)).toEqual({ ...data, panelOpacity: null });
    expect(parseUiSettings({ ...data, panel_opacity: null })).toEqual({
      ...data,
      panelOpacity: null,
    });
  });

  it("고른 판의 바탕 진하기를 읽는다", () => {
    const data = { theme: "dark", locale: "ko", motion: "os", veil: DEFAULT_VEIL };

    expect(parseUiSettings({ ...data, panel_opacity: 40 })?.panelOpacity).toBe(40);
    expect(parseUiSettings({ ...data, panel_opacity: 39 })).toBeNull();
    expect(parseUiSettings({ ...data, panel_opacity: "80" })).toBeNull();
  });

  it("모양이 다르거나 모르는 값이면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      "light",
      { theme: "light" },
      { theme: "sepia", locale: "ko", motion: "os", veil: DEFAULT_VEIL },
      { theme: "dark", locale: "jp", motion: "os", veil: DEFAULT_VEIL },
      { theme: "dark", locale: "ko" },
      { theme: "dark", locale: "ko", motion: "slow" },
      { theme: "dark", locale: "ko", motion: "os" },
      { theme: "dark", locale: "ko", motion: "os", veil: { minimized: 80 } },
      { theme: "dark", locale: "ko", motion: "os", veil: { minimized: 40, maximized: 86 } },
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
    expect(sanitizeUiSettingsPatch({ veil: { maximized: 90 } })).toEqual({
      veil: { maximized: 90 },
    });
    expect(sanitizeUiSettingsPatch({ panel_opacity: 70 })).toEqual({ panelOpacity: 70 });
  });

  it("모르는 항목이나 값이 하나라도 있으면 받지 않는다", () => {
    expect(sanitizeUiSettingsPatch({ theme: "sepia" })).toBeNull();
    expect(sanitizeUiSettingsPatch({ locale: 3 })).toBeNull();
    expect(sanitizeUiSettingsPatch({ motion: "slow" })).toBeNull();
    expect(sanitizeUiSettingsPatch({ theme: "light", accent: "red" })).toBeNull();
    expect(sanitizeUiSettingsPatch({ veil: { minimized: 49 } })).toBeNull();
    expect(sanitizeUiSettingsPatch({ veil: {} })).toBeNull();
    expect(sanitizeUiSettingsPatch({ theme: "light", veil: 80 })).toBeNull();
    expect(sanitizeUiSettingsPatch({ panel_opacity: 101 })).toBeNull();
    expect(sanitizeUiSettingsPatch({ panel_opacity: null })).toBeNull();
    expect(sanitizeUiSettingsPatch({ panelOpacity: 70 })).toBeNull();
  });

  it("바꿀 것이 없으면 받지 않는다", () => {
    expect(sanitizeUiSettingsPatch({})).toBeNull();
  });
});

describe("toUiSettingsBody", () => {
  it("판의 바탕 진하기만 주고받는 이름으로 바꾼다", () => {
    expect(toUiSettingsBody({ theme: "light", veil: { minimized: 70 } })).toEqual({
      theme: "light",
      veil: { minimized: 70 },
    });
    expect(toUiSettingsBody({ panelOpacity: 55 })).toEqual({ panel_opacity: 55 });
  });
});

describe("판의 바탕 진하기", () => {
  it("범위 안의 정수만 받는다", () => {
    expect(isPanelOpacity(40)).toBe(true);
    expect(isPanelOpacity(100)).toBe(true);
    expect(isPanelOpacity(39)).toBe(false);
    expect(isPanelOpacity(70.5)).toBe(false);
    expect(isPanelOpacity("70")).toBe(false);
  });

  it("고른 적이 없으면 테마가 정한 값을 보인다", () => {
    expect(effectivePanelOpacity(null, "dark")).toBe(92);
    expect(effectivePanelOpacity(null, "light")).toBe(86);
    expect(effectivePanelOpacity(55, "light")).toBe(55);
  });

  it("퍼센트를 CSS의 진하기로 바꾼다", () => {
    expect(toPanelAlpha(92)).toBe("0.92");
    expect(toPanelAlpha(100)).toBe("1.00");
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

describe("막의 투명도", () => {
  it("50에서 100 사이의 정수만 받는다", () => {
    expect(isVeilPercent(50)).toBe(true);
    expect(isVeilPercent(100)).toBe(true);
    expect(isVeilPercent(49)).toBe(false);
    expect(isVeilPercent(101)).toBe(false);
    expect(isVeilPercent(80.5)).toBe(false);
    expect(isVeilPercent("80")).toBe(false);
    expect(isVeilPercent(null)).toBe(false);
  });

  it("두 모드의 값이 모두 있어야 읽는다", () => {
    expect(parseVeil({ minimized: 80, maximized: 86 })).toEqual(DEFAULT_VEIL);
    expect(parseVeil({ minimized: 80 })).toBeNull();
    expect(parseVeil({ minimized: 80, maximized: "86" })).toBeNull();
    expect(parseVeil(null)).toBeNull();
  });

  it("바꿀 모드만 고르고, 모르는 모드나 범위 밖의 값은 받지 않는다", () => {
    expect(sanitizeVeilPatch({ minimized: 70 })).toEqual({ minimized: 70 });
    expect(sanitizeVeilPatch({ minimized: 70, maximized: 100 })).toEqual({
      minimized: 70,
      maximized: 100,
    });
    expect(sanitizeVeilPatch({ side: 70 })).toBeNull();
    expect(sanitizeVeilPatch({ minimized: 120 })).toBeNull();
    expect(sanitizeVeilPatch([70])).toBeNull();
    expect(sanitizeVeilPatch({})).toBeNull();
  });

  it("투명도를 막의 진하기로 바꾼다. 처음 값은 토큰의 값과 같다", () => {
    expect(toVeilAlpha(DEFAULT_VEIL.minimized)).toBe("0.20");
    expect(toVeilAlpha(DEFAULT_VEIL.maximized)).toBe("0.14");
    expect(toVeilAlpha(100)).toBe("0.00");
    expect(toVeilAlpha(50)).toBe("0.50");
  });
});
