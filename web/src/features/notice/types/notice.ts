/**
 * @file notice.ts
 * @description 알림 판(HD-06)의 타입 — 지금 울리는 알람과 알림, 예약을 수행한 결과, 음성을 만들지 못한다는 알림입니다.
 * @module features/notice/types/notice
 *
 * 낱말은 백엔드(backend/app/schemas/alarms.py, voice_status.py)와 같습니다.
 */

/** 상태 스트림에서 울리는 알람과 알림의 목록을 알리는 사건의 이름. 백엔드와 같습니다. */
export const ALARMS_EVENT = "alarms";

/** 상태 스트림에서 닫지 않은 결과의 목록을 알리는 사건의 이름. 백엔드와 같습니다. */
export const SCHEDULE_RESULTS_EVENT = "schedule_results";

/** 상태 스트림에서 음성을 만들 수 있는지를 알리는 사건의 이름. 백엔드(schemas/voice_status.py)와 같습니다. */
export const SPEECH_OUTPUT_EVENT = "speech_output";

/** "5분 뒤 다시" 단추가 미루는 시간(분). */
export const SNOOZE_MINUTES = 5;

/** 울리는 것의 종류. 알람은 대답할 때까지 소리가 나고, 알림은 한 번 말하고 화면에 남습니다. */
export const RINGING_KINDS = ["alarm", "reminder"] as const;

export type RingingKind = (typeof RINGING_KINDS)[number];

export type RingingItem = {
  /** 수행 기록의 번호 */
  id: string;
  kind: RingingKind;
  /** 사용자가 지은 이름 */
  title: string;
  /** 돌아올 예정이던 때(ISO 8601) */
  expectedAt: string;
};

/** 결과를 남긴 예약의 종류. */
export const RESULT_KINDS = ["command", "power"] as const;

export type ResultKind = (typeof RESULT_KINDS)[number];

/** 결과가 끝난 모양. */
export const RESULT_STATUSES = ["succeeded", "failed"] as const;

export type ResultStatus = (typeof RESULT_STATUSES)[number];

export type ResultItem = {
  /** 수행 기록의 번호 */
  id: string;
  kind: ResultKind;
  /** 예약의 이름 */
  title: string;
  status: ResultStatus;
  /** 결과의 글. 명령 예약이면 프라이데이의 답입니다. */
  summary: string;
  /** 끝난 때(ISO 8601) */
  finishedAt: string;
};
