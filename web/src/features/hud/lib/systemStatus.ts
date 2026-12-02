/**
 * @file systemStatus.ts
 * @description 백엔드의 상태 점검 답을 시스템 판의 상태로 바꾸고 요약합니다.
 * @module features/hud/lib/systemStatus
 */

import type { BackendResult } from "@/common/types/backend";
import { buildSystemOverview, parseSystemOverview } from "@/features/hud/lib/systemOverview";
import {
  COMPONENT_IDS,
  COMPONENT_STATES,
  INTERNET_STATES,
  type ComponentId,
  type ComponentState,
  type ComponentStatus,
  type InternetState,
  type SystemStatus,
  type SystemStatusSummary,
} from "@/features/hud/types/systemStatus";

type BackendReadiness = {
  database: ComponentState;
  hostAgent: ComponentState;
  internet: InternetState;
};

/**
 * 값이 객체인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} null이 아닌 객체이면 true
 */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/**
 * 값이 구성 요소의 상태인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 상태 값이면 true
 */
function isComponentState(value: unknown): value is ComponentState {
  return COMPONENT_STATES.some((state) => state === value);
}

/**
 * 값을 인터넷 연결의 상태로 읽습니다.
 * @param {unknown} value - 읽을 값
 * @returns {InternetState} 읽은 상태. 모르는 값이면 unknown
 */
function readInternetState(value: unknown): InternetState {
  return INTERNET_STATES.find((state) => state === value) ?? "unknown";
}

/**
 * 값이 구성 요소의 이름인지 확인합니다.
 * @param {unknown} value - 확인할 값
 * @returns {boolean} 구성 요소 이름이면 true
 */
function isComponentId(value: unknown): value is ComponentId {
  return COMPONENT_IDS.some((componentId) => componentId === value);
}

/**
 * 백엔드의 준비 상태 답(/health/ready)을 읽습니다.
 * @param {unknown} data - 백엔드가 준 JSON
 * @returns {BackendReadiness | null} 읽은 상태. 모양이 다르면 null
 */
function parseBackendReadiness(data: unknown): BackendReadiness | null {
  if (!isRecord(data)) {
    return null;
  }
  const database = data.database;
  const hostAgent = data.host_agent;
  if (!isComponentState(database) || !isComponentState(hostAgent)) {
    return null;
  }
  // 인터넷 상태는 없거나 모르는 값이어도 나머지 답을 버리지 않습니다.
  return { database, hostAgent, internet: readInternetState(data.internet) };
}

/**
 * 백엔드에 물은 두 결과로 시스템 판의 상태를 만듭니다.
 * @param {BackendResult} result - 백엔드의 준비 상태(/health/ready)를 물은 결과
 * @param {BackendResult} overviewResult - 시스템 개요(/system/overview)를 물은 결과
 * @param {Date} checkedAt - 확인한 시각
 * @returns {SystemStatus} 시스템 판이 보여 줄 상태
 */
export function buildSystemStatus(
  result: BackendResult,
  overviewResult: BackendResult,
  checkedAt: Date,
): SystemStatus {
  // 운영 모드, GPU 메모리, 대화 모델. 읽지 못했으면 모름으로 두고 나머지는 그대로 보입니다.
  const overview = buildSystemOverview(overviewResult);
  // 웹 서버는 이 답을 만들고 있으므로 정상입니다.
  const web: ComponentStatus = { id: "web", state: "ok" };
  const readiness = result.kind === "ok" ? parseBackendReadiness(result.data) : null;

  // 백엔드에 닿지 못했거나 답이 이상하면, 백엔드 뒤의 것들은 알 수 없습니다.
  if (readiness === null) {
    const backendState: ComponentState = result.kind === "unreachable" ? "down" : "unknown";
    return {
      ...overview,
      checkedAt: checkedAt.toISOString(),
      internet: "unknown",
      components: [
        web,
        { id: "backend", state: backendState },
        { id: "database", state: "unknown" },
        { id: "hostAgent", state: "unknown" },
      ],
    };
  }

  return {
    ...overview,
    checkedAt: checkedAt.toISOString(),
    internet: readiness.internet,
    components: [
      web,
      { id: "backend", state: "ok" },
      { id: "database", state: readiness.database },
      { id: "hostAgent", state: readiness.hostAgent },
    ],
  };
}

/**
 * 웹 서버가 준 상태 답(/api/health)을 읽습니다.
 * @param {unknown} data - 웹 서버가 준 JSON
 * @returns {SystemStatus | null} 읽은 상태. 모양이 다르면 null
 */
export function parseSystemStatus(data: unknown): SystemStatus | null {
  if (!isRecord(data) || typeof data.checkedAt !== "string" || !Array.isArray(data.components)) {
    return null;
  }

  const components: ComponentStatus[] = [];
  for (const item of data.components as unknown[]) {
    if (!isRecord(item) || !isComponentId(item.id) || !isComponentState(item.state)) {
      return null;
    }
    components.push({ id: item.id, state: item.state });
  }
  return {
    ...parseSystemOverview(data),
    checkedAt: data.checkedAt,
    internet: readInternetState(data.internet),
    components,
  };
}

/**
 * 구성 요소 가운데 몇 개가 정상인지 셉니다.
 * @param {SystemStatus} status - 구성 요소별 상태
 * @returns {SystemStatusSummary} 정상인 수, 전체 수, 확인이 필요한 수
 */
export function summarizeSystemStatus(status: SystemStatus): SystemStatusSummary {
  const totalCount = status.components.length;
  const okCount = status.components.filter((component) => component.state === "ok").length;
  return {
    okCount,
    totalCount,
    attentionCount: totalCount - okCount,
    isAllOk: okCount === totalCount,
  };
}
