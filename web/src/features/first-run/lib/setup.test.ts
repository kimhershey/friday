/**
 * @file setup.test.ts
 * @description 첫 설정의 상태 읽기와, 크기 적기, 준비된 모델 세기를 확인합니다.
 * @module features/first-run/lib/setup.test
 */

import { describe, expect, it } from "vitest";

import { parseSetupCompletion, parseSetupStatus } from "@/features/first-run/lib/setupParse";
import {
  chatModelTone,
  checkTone,
  countReadyModels,
  formatGigabytesFromBytes,
  formatGigabytesFromMb,
  hasChatModel,
  speechModelTone,
} from "@/features/first-run/lib/setupView";

const STATUS = {
  completed_at: null,
  pc: {
    os: { state: "ok", platform: "win32", version: "10.0.22631" },
    gpu: { total_mb: 32768, budget_mb: 22528 },
    disk: { free_bytes: 442381631488 },
    chrome: "ok",
  },
  models: {
    chat: {
      name: "Gemma 4 31B",
      quantization: "Q4_K_M",
      size_bytes: 19756849561,
      status: "available",
    },
    stt: { name: "large-v3-turbo", state: "ready" },
    tts: { name: "CosyVoice2-0.5B", state: "not_configured" },
    used_mb: 19456,
    budget_mb: 22528,
  },
};

describe("parseSetupStatus", () => {
  it("백엔드의 이름을 화면의 이름으로 옮긴다", () => {
    expect(parseSetupStatus(STATUS)).toEqual({
      completedAt: null,
      pc: {
        os: { state: "ok", platform: "win32", version: "10.0.22631" },
        gpuTotalMb: 32768,
        gpuBudgetMb: 22528,
        diskFreeBytes: 442381631488,
        chrome: "ok",
      },
      models: {
        chat: {
          name: "Gemma 4 31B",
          quantization: "Q4_K_M",
          sizeBytes: 19756849561,
          status: "available",
        },
        stt: { name: "large-v3-turbo", state: "ready" },
        tts: { name: "CosyVoice2-0.5B", state: "not_configured" },
        usedMb: 19456,
        budgetMb: 22528,
      },
    });
  });

  it("알아보지 못한 값과 빈 대화 자리를 그대로 받는다", () => {
    const unknown = {
      completed_at: "2026-12-05T09:00:00+00:00",
      pc: {
        os: { state: "unknown", platform: null, version: null },
        gpu: { total_mb: null, budget_mb: 22528 },
        disk: { free_bytes: null },
        chrome: "problem",
      },
      models: { ...STATUS.models, chat: null },
    };

    const parsed = parseSetupStatus(unknown);

    expect(parsed?.completedAt).toBe("2026-12-05T09:00:00+00:00");
    expect(parsed?.pc.gpuTotalMb).toBeNull();
    expect(parsed?.pc.diskFreeBytes).toBeNull();
    expect(parsed?.models.chat).toBeNull();
  });

  it("모양이 다르면 받지 않는다", () => {
    expect(parseSetupStatus(null)).toBeNull();
    expect(parseSetupStatus({ ...STATUS, pc: { ...STATUS.pc, chrome: "maybe" } })).toBeNull();
    expect(parseSetupStatus({ ...STATUS, pc: { ...STATUS.pc, os: { state: "ok" } } })).toBeNull();
    expect(
      parseSetupStatus({
        ...STATUS,
        models: { ...STATUS.models, stt: { name: "large-v3-turbo", state: "asleep" } },
      }),
    ).toBeNull();
    // 대화 모델이 있는데 모양이 다르면, 빈 자리로 잘못 보이지 않게 통째로 받지 않습니다.
    expect(
      parseSetupStatus({ ...STATUS, models: { ...STATUS.models, chat: { name: "Gemma" } } }),
    ).toBeNull();
  });
});

describe("크기 적기", () => {
  it("딱 떨어지면 소수를 적지 않는다", () => {
    expect(formatGigabytesFromMb(32768)).toBe("32");
    expect(formatGigabytesFromMb(22630)).toBe("22.1");
    expect(formatGigabytesFromBytes(442381631488)).toBe("412");
    expect(formatGigabytesFromBytes(536870912)).toBe("0.5");
  });
});

describe("모델 세기", () => {
  const parsed = parseSetupStatus(STATUS);

  it("쓸 수 있는 모델만 센다", () => {
    expect(parsed).not.toBeNull();
    if (parsed === null) {
      return;
    }
    // 음성 합성은 설정을 적지 않아 준비되지 않았습니다.
    expect(countReadyModels(parsed.models)).toBe(2);
    expect(hasChatModel(parsed.models)).toBe(true);

    const importing = {
      ...parsed.models,
      chat: { ...parsed.models.chat!, status: "verifying" as const },
    };
    expect(countReadyModels(importing)).toBe(1);
    expect(hasChatModel(importing)).toBe(false);
    expect(hasChatModel({ ...parsed.models, chat: null })).toBe(false);
  });

  it("준비된 것만 맞음으로 칠한다", () => {
    expect(checkTone("ok")).toBe("ok");
    expect(checkTone("problem")).toBe("warn");
    expect(checkTone("unknown")).toBe("warn");
    expect(chatModelTone("available")).toBe("ok");
    expect(chatModelTone("failed")).toBe("warn");
    expect(chatModelTone(null)).toBe("warn");
    expect(speechModelTone("ready")).toBe("ok");
    expect(speechModelTone("stopped")).toBe("warn");
  });
});

describe("parseSetupCompletion", () => {
  it("마친 시각을 읽는다", () => {
    expect(parseSetupCompletion({ completed_at: null })).toEqual({ completedAt: null });
    expect(parseSetupCompletion({ completed_at: "2026-12-05T09:00:00+00:00" })).toEqual({
      completedAt: "2026-12-05T09:00:00+00:00",
    });
  });

  it("모양이 다르면 받지 않는다", () => {
    // 마쳤는지 알 수 없는 답을 "아직"으로 잘못 읽지 않습니다.
    expect(parseSetupCompletion(null)).toBeNull();
    expect(parseSetupCompletion({})).toBeNull();
    expect(parseSetupCompletion({ completed_at: 1 })).toBeNull();
  });
});
