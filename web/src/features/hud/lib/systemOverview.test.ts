/**
 * @file systemOverview.test.ts
 * @description 시스템 판의 윗부분(운영 모드, GPU 메모리, 대화 모델)을 읽고 셈하는 계산을 확인합니다.
 * @module features/hud/lib/systemOverview.test
 */

import { describe, expect, it } from "vitest";

import {
  UNKNOWN_OVERVIEW,
  buildSystemOverview,
  parseSystemOverview,
  toGpuGauge,
} from "@/features/hud/lib/systemOverview";
import { buildSystemStatus, parseSystemStatus } from "@/features/hud/lib/systemStatus";

const CHECKED_AT = new Date("2026-12-01T00:00:00.000Z");

const BACKEND_OVERVIEW = {
  operating_mode: "normal",
  gpu_memory: { used_mb: 22630, total_mb: 32768 },
  main_model: "Gemma 4 31B",
};

describe("buildSystemOverview", () => {
  it("백엔드의 답을 운영 모드, GPU 메모리, 모델로 옮긴다", () => {
    const overview = buildSystemOverview({ kind: "ok", data: BACKEND_OVERVIEW });

    expect(overview).toEqual({
      operatingMode: "normal",
      yieldingTo: null,
      gpuMemory: { usedMb: 22630, totalMb: 32768 },
      mainModel: { state: "assigned", name: "Gemma 4 31B" },
    });
  });

  it("재지 못한 GPU와 빈 자리를 모르는 것과 구분한다", () => {
    const data = {
      operating_mode: "yield",
      yielding_to: "game.exe",
      gpu_memory: null,
      main_model: null,
    };

    const overview = buildSystemOverview({ kind: "ok", data });

    expect(overview).toEqual({
      operatingMode: "yield",
      yieldingTo: "game.exe",
      gpuMemory: null,
      mainModel: { state: "empty" },
    });
  });

  it.each([
    { kind: "unreachable" } as const,
    { kind: "rejected", status: 401 } as const,
    { kind: "ok", data: "normal" } as const,
  ])("백엔드에 닿지 못했거나 답이 이상하면 모두 모름: %j", (result) => {
    expect(buildSystemOverview(result)).toEqual(UNKNOWN_OVERVIEW);
  });

  it("값 하나가 이상해도 나머지는 읽는다", () => {
    const data = {
      operating_mode: "turbo",
      gpu_memory: { used_mb: "22630", total_mb: 32768 },
      main_model: "Gemma 4 31B",
    };

    const overview = buildSystemOverview({ kind: "ok", data });

    expect(overview.operatingMode).toBe("unknown");
    expect(overview.gpuMemory).toBeNull();
    expect(overview.mainModel).toEqual({ state: "assigned", name: "Gemma 4 31B" });
  });

  it("전체가 0인 GPU 메모리는 잰 것으로 보지 않는다", () => {
    const data = { ...BACKEND_OVERVIEW, gpu_memory: { used_mb: 0, total_mb: 0 } };

    expect(buildSystemOverview({ kind: "ok", data }).gpuMemory).toBeNull();
  });
});

describe("buildSystemStatus와 parseSystemStatus", () => {
  it("시스템 개요를 구성 요소의 상태와 함께 싣고, 브라우저가 그대로 읽는다", () => {
    const readiness = { kind: "ok", data: { database: "ok", host_agent: "ok" } } as const;
    const status = buildSystemStatus(
      readiness,
      { kind: "ok", data: BACKEND_OVERVIEW },
      CHECKED_AT,
    );

    expect(status.operatingMode).toBe("normal");
    expect(status.gpuMemory).toEqual({ usedMb: 22630, totalMb: 32768 });
    expect(parseSystemStatus(JSON.parse(JSON.stringify(status)))).toEqual(status);
  });

  it("양보하고 있는 프로그램의 이름도 브라우저까지 그대로 간다", () => {
    const readiness = { kind: "ok", data: { database: "ok", host_agent: "ok" } } as const;
    const overview = { ...BACKEND_OVERVIEW, operating_mode: "minimal", yielding_to: "game.exe" };

    const status = buildSystemStatus(readiness, { kind: "ok", data: overview }, CHECKED_AT);

    expect(status.yieldingTo).toBe("game.exe");
    expect(parseSystemStatus(JSON.parse(JSON.stringify(status)))).toEqual(status);
  });

  it("개요를 읽지 못해도 구성 요소의 상태는 그대로 보인다", () => {
    const readiness = { kind: "ok", data: { database: "ok", host_agent: "down" } } as const;

    const status = buildSystemStatus(readiness, { kind: "unreachable" }, CHECKED_AT);

    expect(status.mainModel).toEqual({ state: "unknown" });
    expect(status.components.map((component) => component.state)).toEqual([
      "ok",
      "ok",
      "ok",
      "down",
    ]);
  });
});

describe("parseSystemOverview", () => {
  it("예전 모양의 답(개요가 없음)은 모두 모름으로 읽는다", () => {
    expect(parseSystemOverview({ checkedAt: "2026-12-01T00:00:00.000Z" })).toEqual(
      UNKNOWN_OVERVIEW,
    );
  });

  it("빈 자리를 읽는다", () => {
    const overview = parseSystemOverview({ mainModel: { state: "empty" } });

    expect(overview.mainModel).toEqual({ state: "empty" });
  });

  it("이름이 없는 배정은 모름으로 읽는다", () => {
    const overview = parseSystemOverview({ mainModel: { state: "assigned" } });

    expect(overview.mainModel).toEqual({ state: "unknown" });
  });
});

describe("toGpuGauge", () => {
  it("시안의 값(22.1 / 32 GB, 69%)을 셈한다", () => {
    const gauge = toGpuGauge({ usedMb: 22630, totalMb: 32768 });

    expect(gauge.percent).toBe(69);
    expect(gauge.usedGb).toBe("22.1");
    expect(gauge.totalGb).toBe("32");
    expect(gauge.freeGb).toBe("9.9");
    expect(gauge.ratio).toBeCloseTo(0.6906, 3);
  });

  it("전체는 소수 한 자리로 맞추고, 그 값이 딱 떨어지면 소수를 뗀다", () => {
    // 그래픽 카드가 알리는 전체는 이름의 용량보다 조금 작습니다(예: 8GB 카드가 8188MiB).
    expect(toGpuGauge({ usedMb: 0, totalMb: 8188 }).totalGb).toBe("8");
    expect(toGpuGauge({ usedMb: 0, totalMb: 32607 }).totalGb).toBe("31.8");
    expect(toGpuGauge({ usedMb: 512, totalMb: 11264 })).toMatchObject({
      usedGb: "0.5",
      totalGb: "11",
      percent: 5,
    });
  });

  it("전체를 넘게 읽혀도 고리는 한 바퀴를 넘지 않는다", () => {
    const gauge = toGpuGauge({ usedMb: 33000, totalMb: 32768 });

    expect(gauge.ratio).toBe(1);
    expect(gauge.percent).toBe(100);
    expect(gauge.freeGb).toBe("0.0");
  });
});
