/**
 * @file quietHours.ts
 * @description 설정 창의 조용한 시간 탭이 다루는 값의 모양입니다. 백엔드(backend/app/schemas/quiet_hours.py)와 같습니다.
 * @module features/settings/types/quietHours
 */

/** 조용한 시간에 소리를 내는 것. */
export const QUIET_RINGS = ["alarms", "alarms_and_reminders"] as const;

export type QuietRings = (typeof QUIET_RINGS)[number];

export type QuietHours = {
  /** 조용한 시간을 쓰는지 */
  isEnabled: boolean;
  /** 시작하는 시각(HH:MM) */
  start: string;
  /** 끝나는 시각(HH:MM) */
  end: string;
  /** 이 시간에 소리를 내는 것 */
  rings: QuietRings;
  /** 지금이 조용한 시간인지 */
  isQuietNow: boolean;
};

/** 조용한 시간에서 바꿀 항목. 적은 것만 바뀝니다. */
export type QuietHoursPatch = Partial<Omit<QuietHours, "isQuietNow">>;
