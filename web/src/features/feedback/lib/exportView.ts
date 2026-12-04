/**
 * @file exportView.ts
 * @description 학습 데이터 창의 내보내기 탭에 보일 모습을 계산합니다: 종류마다 가릴 곳의 수, 가릴 문구를 더할 수 있는지.
 * @module features/feedback/lib/exportView
 */

import {
  MASK_KINDS,
  MAX_PHRASES,
  MAX_PHRASE_LENGTH,
  MIN_PHRASE_LENGTH,
  type MaskCount,
  type MaskKind,
} from "@/features/feedback/types/export";

/**
 * 가릴 곳이 있는 종류만 화면의 순서로 고릅니다.
 * @param {Record<MaskKind, number>} counts - 종류마다의 수
 * @returns {MaskCount[]} 수가 0보다 큰 종류들
 */
export function listMaskCounts(counts: Record<MaskKind, number>): MaskCount[] {
  const listed: MaskCount[] = [];
  for (const kind of MASK_KINDS) {
    if (counts[kind] > 0) {
      listed.push({ kind, count: counts[kind] });
    }
  }
  return listed;
}

/**
 * 적은 글을 가릴 문구로 더할 수 있는지 봅니다.
 * @param {readonly string[]} phrases - 이미 등록한 문구
 * @param {string} draft - 새로 적은 글
 * @returns {boolean} 길이가 맞고, 같은 문구가 없고, 자리가 남았으면 true
 */
export function canAddPhrase(phrases: readonly string[], draft: string): boolean {
  const phrase = draft.trim();
  if (phrase.length < MIN_PHRASE_LENGTH || phrase.length > MAX_PHRASE_LENGTH) {
    return false;
  }
  if (phrases.length >= MAX_PHRASES) {
    return false;
  }
  return !phrases.includes(phrase);
}
