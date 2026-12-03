/**
 * @file export.ts
 * @description 학습 데이터 내보내기(TR-06, TR-12)의 타입입니다. 낱말은 백엔드와 같습니다.
 * @module features/feedback/types/export
 */

/** 가린 것의 종류. 놓인 순서가 화면에 적는 순서입니다(시안 WData). */
export const MASK_KINDS = ["phone", "address", "secret", "email", "account", "phrase"] as const;

export type MaskKind = (typeof MASK_KINDS)[number];

/** 등록할 수 있는 가릴 문구의 길이와 수. 백엔드의 한도와 같습니다. */
export const MIN_PHRASE_LENGTH = 2;
export const MAX_PHRASE_LENGTH = 200;
export const MAX_PHRASES = 100;

/** 가린 글의 한 토막. 가린 토막의 글은 묶음에 적힐 꼬리표입니다. */
export type MaskSegment = {
  text: string;
  /** 가린 것의 종류. 그대로 둔 토막이면 null */
  mask: MaskKind | null;
};

/** 가릴 곳이 있는 표본 하나의 미리 보기. */
export type PreviewItem = {
  sampleId: string;
  question: MaskSegment[];
  answer: MaskSegment[];
  maskCount: number;
};

/** 내보내기 전의 미리 보기. */
export type ExportPreview = {
  /** 확정한 표본의 수 */
  sampleCount: number;
  /** 그 가운데 검사한 수 */
  scannedCount: number;
  /** 가릴 곳이 있는 표본의 수 */
  flaggedCount: number;
  /** 가릴 곳의 수 */
  maskTotal: number;
  maskCounts: Record<MaskKind, number>;
  items: PreviewItem[];
};

/** 종류 하나와 그 종류로 가릴 곳의 수. */
export type MaskCount = {
  kind: MaskKind;
  count: number;
};
