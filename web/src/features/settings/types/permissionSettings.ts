/**
 * @file permissionSettings.ts
 * @description 설정 창의 권한 탭이 다루는 값의 모양입니다. 백엔드(backend/app/schemas/permission_settings.py)와 같습니다.
 * @module features/settings/types/permissionSettings
 */

export type PermissionSettings = {
  /** 승인을 물은 뒤 대답을 기다리는 시간(초) */
  approvalWaitSeconds: number;
  /** 고를 수 있는 시간(초) */
  approvalWaitChoices: number[];
  /** 환경변수로 허용한 내부 주소. 화면에서 뺄 수 없습니다. */
  fixedInternalHosts: string[];
  /** 설정 창에서 더한 내부 주소 */
  internalHosts: string[];
};

/** 설정 창에서 더할 수 있는 내부 주소의 수. 백엔드의 한도와 같습니다. */
export const MAX_INTERNAL_HOSTS = 20;

/** 주소를 더하려 할 때 틀린 곳. */
export type HostDraftProblem = "empty" | "shape" | "duplicate" | "full";
