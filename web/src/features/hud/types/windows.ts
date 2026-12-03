/**
 * @file windows.ts
 * @description 주 화면 위에 여는 기능 창의 이름과, 지금 열 수 있는 창의 목록입니다.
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
