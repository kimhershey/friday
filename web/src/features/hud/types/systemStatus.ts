/**
 * @file systemStatus.ts
 * @description 주 화면의 시스템 판이 보여 주는 구성 요소 상태의 타입입니다.
 * @module features/hud/types/systemStatus
 */

/** 상태를 보여 주는 구성 요소. 구현 단계가 나아가면 여기에 더합니다. */
export const COMPONENT_IDS = ["web", "backend", "database", "hostAgent"] as const;

export type ComponentId = (typeof COMPONENT_IDS)[number];

/** ok는 정상, down은 멈춤, unknown은 물어볼 길이 끊겨 알 수 없음. */
export const COMPONENT_STATES = ["ok", "down", "unknown"] as const;

export type ComponentState = (typeof COMPONENT_STATES)[number];

export type ComponentStatus = {
  id: ComponentId;
  state: ComponentState;
};

/** GET /api/health 의 응답. */
export type SystemStatus = {
  /** 확인한 시각(ISO 8601, UTC) */
  checkedAt: string;
  /** 구성 요소별 상태. 화면에 보이는 순서입니다. */
  components: ComponentStatus[];
};

export type SystemStatusSummary = {
  okCount: number;
  totalCount: number;
  /** 정상이 아닌 구성 요소의 수 */
  attentionCount: number;
  isAllOk: boolean;
};
