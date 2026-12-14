/**
 * @file systemOverview.ts
 * @description 시스템 판의 윗부분(운영 모드, GPU 메모리, 대화 모델)을 읽고 화면에 적을 값으로 셈합니다.
 * @module features/hud/lib/systemOverview
 */

import { isRecord } from "@/common/lib/apiError";
import type { BackendResult } from "@/common/types/backend";
import {
  OPERATING_MODES,
  type GpuMemory,
  type MainModel,
  type OperatingModeState,
  type SystemOverview,
} from "@/features/hud/types/systemStatus";

const MB_PER_GB = 1024;
const PERCENT = 100;

/** 백엔드에 닿지 못했거나 답이 이상할 때의 값. 아는 것이 없습니다. */
export const UNKNOWN_OVERVIEW: SystemOverview = {
  operatingMode: "unknown",
  yieldingTo: null,
  gpuMemory: null,
  mainModel: { state: "unknown" },
};

/** GPU 메모리를 고리와 글자로 그릴 값. */
export type GpuGauge = {
  /** 쓰는 비율(0~1) */
  ratio: number;
  /** 쓰는 비율(정수 퍼센트) */
  percent: number;
  /** 쓰는 양(GB, 소수 한 자리) */
  usedGb: string;
  /** 전체(GB, 딱 떨어지면 소수 없이) */
  totalGb: string;
  /** 남은 양(GB, 소수 한 자리). 전체를 넘게 읽히면 0.0 */
  freeGb: string;
};

/**
 * 값을 운영 모드로 읽습니다.
 * @param {unknown} value - 읽을 값
 * @returns {OperatingModeState} 운영 모드. 모르는 값이면 unknown
 */
function readOperatingMode(value: unknown): OperatingModeState {
  return OPERATING_MODES.find((mode) => mode === value) ?? "unknown";
}

/**
 * 값을 양보하고 있는 프로그램의 이름으로 읽습니다.
 * @param {unknown} value - 읽을 값
 * @returns {string | null} 프로그램의 이름. 글이 아니거나 비었으면 null
 */
function readProgramName(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/**
 * 값이 0 이상의 수인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 0 이상의 유한한 수이면 true
 */
function isAmount(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

/**
 * GPU 메모리를 읽습니다. 전체가 0이면 잰 것이 아닙니다.
 * @param {unknown} used - 쓰는 양(MB)
 * @param {unknown} total - 전체(MB)
 * @returns {GpuMemory | null} 읽은 값. 모양이 다르면 null
 */
function readGpuMemory(used: unknown, total: unknown): GpuMemory | null {
  if (!isAmount(used) || !isAmount(total) || total <= 0) {
    return null;
  }
  return { usedMb: used, totalMb: total };
}

/**
 * 백엔드의 시스템 개요 답(/system/overview)으로 시스템 판의 윗부분을 만듭니다.
 * @param {BackendResult} result - 백엔드에 물은 결과
 * @returns {SystemOverview} 운영 모드, GPU 메모리, 대화 모델. 닿지 못했으면 모두 모름
 */
export function buildSystemOverview(result: BackendResult): SystemOverview {
  if (result.kind !== "ok" || !isRecord(result.data)) {
    return UNKNOWN_OVERVIEW;
  }
  const data = result.data;

  // GPU 메모리는 작업 실행기가 재지 못했으면 null로 옵니다.
  const gpu = isRecord(data.gpu_memory) ? data.gpu_memory : null;
  const gpuMemory = gpu === null ? null : readGpuMemory(gpu.used_mb, gpu.total_mb);

  // 대화 자리가 비어 있으면 이름이 null로 옵니다.
  let mainModel: MainModel = { state: "unknown" };
  if (typeof data.main_model === "string") {
    mainModel = { state: "assigned", name: data.main_model };
  } else if (data.main_model === null) {
    mainModel = { state: "empty" };
  }

  return {
    operatingMode: readOperatingMode(data.operating_mode),
    yieldingTo: readProgramName(data.yielding_to),
    gpuMemory,
    mainModel,
  };
}

/**
 * 웹 서버의 답(/api/health)에서 시스템 판의 윗부분을 읽습니다. 없거나 모르는 값은 모름으로 둡니다.
 * @param {Record<string, unknown>} data - 웹 서버가 준 JSON
 * @returns {SystemOverview} 운영 모드, GPU 메모리, 대화 모델
 */
export function parseSystemOverview(data: Record<string, unknown>): SystemOverview {
  const gpu = isRecord(data.gpuMemory) ? data.gpuMemory : null;
  const gpuMemory = gpu === null ? null : readGpuMemory(gpu.usedMb, gpu.totalMb);

  const model = isRecord(data.mainModel) ? data.mainModel : null;
  let mainModel: MainModel = { state: "unknown" };
  if (model !== null && model.state === "assigned" && typeof model.name === "string") {
    mainModel = { state: "assigned", name: model.name };
  } else if (model !== null && model.state === "empty") {
    mainModel = { state: "empty" };
  }

  return {
    operatingMode: readOperatingMode(data.operatingMode),
    yieldingTo: readProgramName(data.yieldingTo),
    gpuMemory,
    mainModel,
  };
}

/**
 * 기가바이트 수를 적습니다. 딱 떨어지면 소수를 떼어 "32", 아니면 "22.1"처럼 적습니다.
 * @param {number} megabytes - 메가바이트 수
 * @param {boolean} keepsDecimal - 딱 떨어져도 소수 한 자리를 남길지
 * @returns {string} 기가바이트 수
 */
function formatGigabytes(megabytes: number, keepsDecimal: boolean): string {
  const text = (megabytes / MB_PER_GB).toFixed(1);
  if (!keepsDecimal && text.endsWith(".0")) {
    return text.slice(0, -2);
  }
  return text;
}

/**
 * GPU 메모리를 고리와 글자로 그릴 값으로 셈합니다.
 * @param {GpuMemory} memory - 쓰는 양과 전체(MB)
 * @returns {GpuGauge} 비율과 적을 글자
 */
export function toGpuGauge(memory: GpuMemory): GpuGauge {
  // 다른 프로그램이 함께 써 전체를 넘게 읽혀도 고리는 한 바퀴를 넘지 않습니다.
  const ratio = Math.min(Math.max(memory.usedMb / memory.totalMb, 0), 1);
  return {
    ratio,
    percent: Math.round(ratio * PERCENT),
    usedGb: formatGigabytes(memory.usedMb, true),
    totalGb: formatGigabytes(memory.totalMb, false),
    freeGb: formatGigabytes(Math.max(memory.totalMb - memory.usedMb, 0), true),
  };
}
