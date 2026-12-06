/**
 * @file windows.ts
 * @description 주 화면 위에 여는 기능 창의 이름과, 지금 열 수 있는 창의 목록, 말로 창을 열고 닫게 하는 알림의 이름입니다.
 * @module features/hud/types/windows
 */

/** 메뉴에 놓이는 기능 창. 놓인 순서가 메뉴의 순서입니다. */
export const FEATURE_WINDOWS = [
  "models",
  "memory",
  "approvals",
  "jobs",
  "activity",
  "tools",
  "schedules",
  "trainingData",
  "settings",
  "gesture",
] as const;

export type FeatureWindowId = (typeof FEATURE_WINDOWS)[number];

/** 지금 구현되어 열 수 있는 기능 창. 구현 단계마다 여기에 더합니다. */
export const AVAILABLE_WINDOWS: readonly FeatureWindowId[] = [
  "models",
  "memory",
  "approvals",
  "jobs",
  "activity",
  "tools",
  "schedules",
  "trainingData",
  "settings",
];

/** 2단계(웹캠)에서 여는 기능 창. */
export const STAGE_TWO_WINDOWS: readonly FeatureWindowId[] = ["gesture"];

/** 주 화면 위에 떠 있는 창: 메뉴이거나 기능 창 하나. 없으면 null */
export type OpenWindow = "menu" | FeatureWindowId | null;

/** 상태 스트림에서 기능 창을 열거나 닫으라고 알리는 사건의 이름. 백엔드(schemas/voice_status.py)와 같습니다. */
export const WINDOW_EVENT = "window";

/** 백엔드가 부르는 기능 창의 이름과 이 화면의 창 이름의 짝(UI-17). */
export const WINDOW_BY_COMMAND_NAME: Readonly<Record<string, FeatureWindowId>> = {
  models: "models",
  memory: "memory",
  approvals: "approvals",
  jobs: "jobs",
  activity: "activity",
  tools: "tools",
  schedules: "schedules",
  training_data: "trainingData",
  settings: "settings",
};
