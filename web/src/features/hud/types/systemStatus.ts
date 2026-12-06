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

/** online은 인터넷에 닿음, offline은 끊김, unknown은 아직 알아보지 못했거나 물어볼 길이 끊김. */
export const INTERNET_STATES = ["online", "offline", "unknown"] as const;

export type InternetState = (typeof INTERNET_STATES)[number];

/** GPU 운영 모드. 백엔드(shared/domain/operating_mode.py)와 같습니다. */
export const OPERATING_MODES = ["normal", "yield", "minimal"] as const;

/** unknown은 백엔드에 닿지 못해 알 수 없음. */
export type OperatingModeState = (typeof OPERATING_MODES)[number] | "unknown";

/** 이 PC의 GPU를 통틀어 잰 메모리(MB). */
export type GpuMemory = {
  usedMb: number;
  totalMb: number;
};

/** 대화 자리의 모델. empty는 자리가 비어 있음, unknown은 알 수 없음. */
export type MainModel = { state: "assigned"; name: string } | { state: "empty" } | { state: "unknown" };

/** 시스템 판의 윗부분. */
export type SystemOverview = {
  /** GPU 운영 모드 */
  operatingMode: OperatingModeState;
  /** GPU를 양보하고 있는 프로그램의 실행 파일 이름. 양보하고 있지 않거나 알 수 없으면 null */
  yieldingTo: string | null;
  /** GPU 메모리. 재지 못했거나 알 수 없으면 null */
  gpuMemory: GpuMemory | null;
  /** 대화 자리의 모델 */
  mainModel: MainModel;
};

/** GET /api/health 의 응답. */
export type SystemStatus = SystemOverview & {
  /** 확인한 시각(ISO 8601, UTC) */
  checkedAt: string;
  /** 인터넷 연결의 상태. 끊겨도 검색 외 기능은 그대로 됩니다. */
  internet: InternetState;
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
