/**
 * @file sampleView.ts
 * @description 학습 데이터 창(FW-08)에 보일 표본의 모습을 계산합니다: 탭의 상태와 수, 평가의 모습, 점수의 색과 글.
 * @module features/feedback/lib/sampleView
 */

import {
  USER_ORIGINS,
  type AutoSignal,
  type SampleCounts,
  type SampleRatingMark,
  type SampleStatus,
  type SampleTab,
  type ScoreTone,
  type TrainingSample,
} from "@/features/feedback/types/sample";

/** 점수의 색을 가르는 경계. 백엔드의 높음과 낮음의 경계와 같습니다. */
const SCORE_HIGH_FROM = 0.7;
const SCORE_LOW_BELOW = 0.4;
const SCORE_DIGITS = 2;

/** 탭마다 보이는 상태. 평가 문항으로 보낸 것은 학습 묶음에서 빠지므로 제외 탭에 함께 둡니다. */
const STATUSES_BY_TAB: Readonly<Record<SampleTab, readonly SampleStatus[]>> = {
  candidate: ["candidate"],
  confirmed: ["confirmed"],
  excluded: ["excluded", "eval"],
};

/**
 * 탭에 보일 표본의 상태를 돌려줍니다.
 * @param {SampleTab} tab - 탭
 * @returns {readonly SampleStatus[]} 그 탭의 상태들
 */
export function statusesOfTab(tab: SampleTab): readonly SampleStatus[] {
  return STATUSES_BY_TAB[tab];
}

/**
 * 탭에 든 표본의 수를 셉니다.
 * @param {SampleCounts} counts - 상태마다의 수
 * @param {SampleTab} tab - 탭
 * @returns {number} 그 탭의 수
 */
export function countOfTab(counts: SampleCounts, tab: SampleTab): number {
  let total = 0;
  for (const status of STATUSES_BY_TAB[tab]) {
    total += counts[status];
  }
  return total;
}

/**
 * 표본에 남은 평가를 화면의 모습으로 바꿉니다.
 * @param {TrainingSample} sample - 표본
 * @returns {SampleRatingMark} 좋음, 나쁨, 직접 준 점수, 고친 답, 자동 신호, 채점 모델 가운데 하나
 */
export function ratingMarkOf(sample: TrainingSample): SampleRatingMark {
  if (sample.kind === "correction") {
    return "corrected";
  }
  if (sample.origin === "auto_signal") {
    return "auto";
  }
  if (sample.origin === "judge") {
    return "judge";
  }
  if (sample.origin === "user_score") {
    return "scored";
  }
  return sample.score >= SCORE_HIGH_FROM ? "good" : "bad";
}

/**
 * 표본의 점수를 사용자가 직접 남겼는지 봅니다. 고친 답도 사용자가 남긴 것입니다.
 * @param {TrainingSample} sample - 표본
 * @returns {boolean} 사용자가 남긴 평가나 고친 답이면 true
 */
export function isRatedByUser(sample: TrainingSample): boolean {
  return USER_ORIGINS.includes(sample.origin);
}

/**
 * 목록의 좁은 칸에 적을 자동 신호를 고릅니다.
 * 다른 신호가 있으면 "다시 묻지 않음"은 빼고, 채점 모델이 점수를 내지 못했다는 표시는 늘 뺍니다.
 * @param {TrainingSample} sample - 표본
 * @returns {AutoSignal[]} 눈에 띄게 적을 신호
 */
export function notableSignalsOf(sample: TrainingSample): AutoSignal[] {
  const shown = sample.signals.filter((signal) => signal !== "judge_unreadable");
  if (shown.length <= 1) {
    return shown;
  }
  return shown.filter((signal) => signal !== "not_reasked");
}

/**
 * 점수의 색을 고릅니다.
 * @param {number} score - 점수(0~1)
 * @returns {ScoreTone} 높음, 가운데, 낮음
 */
export function scoreToneOf(score: number): ScoreTone {
  if (score >= SCORE_HIGH_FROM) {
    return "high";
  }
  if (score < SCORE_LOW_BELOW) {
    return "low";
  }
  return "middle";
}

/**
 * 점수를 소수 둘째 자리까지 적습니다(예: 0.86).
 * @param {number} score - 점수(0~1)
 * @returns {string} 점수의 글
 */
export function formatScore(score: number): string {
  return score.toFixed(SCORE_DIGITS);
}

/**
 * 시각에서 달과 날을 "11-28" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @returns {string} 달과 날. 읽을 수 없는 시각이면 빈 글
 */
export function formatSampleDay(isoTime: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${month}-${day}`;
}

/**
 * 시각을 "11-28 14:05" 꼴로 적습니다.
 * @param {string} isoTime - ISO 8601 시각
 * @returns {string} 달, 날, 시, 분. 읽을 수 없는 시각이면 빈 글
 */
export function formatSampleTime(isoTime: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${formatSampleDay(isoTime)} ${hours}:${minutes}`;
}

/**
 * 건수를 표시 언어의 자릿수 구분에 맞춰 적습니다(예: 1,000).
 * @param {number} count - 건수
 * @param {string} locale - 표시 언어
 * @returns {string} 자릿수를 나눈 숫자
 */
export function formatSampleCount(count: number, locale: string): string {
  return new Intl.NumberFormat(locale).format(count);
}

/**
 * 목록에서 지금 살펴볼 표본을 고릅니다. 고른 것이 목록에서 빠졌으면 첫 표본으로 돌아갑니다.
 * @param {readonly TrainingSample[]} items - 탭의 표본
 * @param {string | null} selectedId - 사용자가 고른 표본의 번호
 * @returns {TrainingSample | null} 살펴볼 표본. 목록이 비었으면 null
 */
export function pickSample(
  items: readonly TrainingSample[],
  selectedId: string | null,
): TrainingSample | null {
  const selected = items.find((item) => item.id === selectedId);
  if (selected !== undefined) {
    return selected;
  }
  return items[0] ?? null;
}
