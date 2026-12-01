/**
 * @file activityView.ts
 * @description 활동 기록 창과 최근 수행 판에 보일 값의 계산 — 결과의 색, 승인을 받은 방식, 시각과 걸린 시간의 표기입니다.
 * @module features/activity/lib/activityView
 */

import type { Activity, ActivityOutcome } from "@/features/activity/types/activity";

/** 결과를 보이는 색의 종류. */
export type ResultTone = "ok" | "bad" | "muted";

/** 승인을 어떻게 거쳤는지. 문구를 고를 때 씁니다. */
export type ApprovalWay =
  | "none"
  | "approvedVoice"
  | "approvedScreen"
  | "deniedVoice"
  | "deniedScreen"
  | "timedOut"
  | "cancelled"
  | "refused";

const TONES: Readonly<Record<ActivityOutcome, ResultTone>> = {
  succeeded: "ok",
  failed: "bad",
  denied: "bad",
  refused: "bad",
  approval_timed_out: "muted",
  cancelled: "muted",
  invalid: "bad",
  timed_out: "bad",
};

const MS_PER_SECOND = 1000;

/**
 * 결과를 보일 색의 종류를 정합니다.
 * @param {ActivityOutcome} outcome - 어떻게 끝났는지
 * @returns {ResultTone} 성공, 실패·거부, 흐림 가운데 하나
 */
export function resultTone(outcome: ActivityOutcome): ResultTone {
  return TONES[outcome];
}

/**
 * 승인을 받고 수행한 기록인지 봅니다. 목록에서 결과 앞에 "승인"을 붙일 때 씁니다.
 * @param {Activity} activity - 기록
 * @returns {boolean} 승인을 받았으면 true
 */
export function wasApproved(activity: Activity): boolean {
  return activity.approvalStatus === "approved";
}

/**
 * 기록이 승인을 어떻게 거쳤는지 정합니다.
 * @param {Activity} activity - 기록
 * @returns {ApprovalWay} 승인 없이 수행, 음성·화면의 승인과 거부, 시간 초과, 취소, 금지 가운데 하나
 */
export function approvalWay(activity: Activity): ApprovalWay {
  const isVoice = activity.approvalChannel === "voice";
  if (activity.approvalStatus === "approved") {
    return isVoice ? "approvedVoice" : "approvedScreen";
  }
  if (activity.approvalStatus === "denied") {
    return isVoice ? "deniedVoice" : "deniedScreen";
  }
  if (activity.approvalStatus === "timed_out") {
    return "timedOut";
  }
  if (activity.approvalStatus === "cancelled") {
    return "cancelled";
  }
  // 승인을 묻지 않은 기록: 금지되어 거부했거나, 승인이 필요 없었습니다.
  return activity.outcome === "refused" ? "refused" : "none";
}

/**
 * 목록의 한 줄에 적을 한 일을 만듭니다. 대상이 있으면 이름 뒤에 붙입니다.
 * @param {Activity} activity - 기록
 * @returns {string} "파일 찾기 · 다운로드 폴더" 같은 글
 */
export function activityHeadline(activity: Activity): string {
  return activity.target === null ? activity.title : `${activity.title} · ${activity.target}`;
}

/**
 * 기록한 때를 적습니다. 오늘만 볼 때는 시각만, 여러 날을 볼 때는 날짜도 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @param {string} locale - 표시 언어
 * @param {boolean} withDate - 날짜도 적을지
 * @returns {string} "14:05:12" 또는 "11. 30. 14:05" 같은 글. 읽을 수 없으면 빈 글
 */
export function formatActivityTime(isoTime: string, locale: string, withDate: boolean): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const options: Intl.DateTimeFormatOptions = withDate
    ? { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }
    : { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
  return new Intl.DateTimeFormat(locale, options).format(date);
}

/**
 * 기록한 때를 시와 분으로 적습니다. 주 화면의 최근 수행 판이 씁니다.
 * @param {string} isoTime - ISO 8601 시각
 * @param {string} locale - 표시 언어
 * @returns {string} "14:05" 같은 글. 읽을 수 없으면 빈 글
 */
export function formatActivityMinute(isoTime: string, locale: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const options: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit", hour12: false };
  return new Intl.DateTimeFormat(locale, options).format(date);
}

/**
 * 걸린 시간을 초로 적습니다. 소수 첫째 자리까지 적습니다.
 * @param {number} durationMs - 걸린 시간(ms)
 * @param {string} locale - 표시 언어
 * @returns {string} "0.4" 같은 글
 */
export function formatSeconds(durationMs: number, locale: string): string {
  const seconds = Math.max(durationMs, 0) / MS_PER_SECOND;
  const formatter = new Intl.NumberFormat(locale, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  return formatter.format(seconds);
}
