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

/** 묶음의 상태. */
export const BUNDLE_STATUSES = ["building", "ready", "failed"] as const;

export type BundleStatus = (typeof BUNDLE_STATUSES)[number];

/** 묶음을 만드는 작업의 단계. 놓인 순서가 수행 순서입니다. */
export const BUNDLE_STEPS = ["collect", "write", "record"] as const;

export type BundleStep = (typeof BUNDLE_STEPS)[number];

/** 묶음에 든 파일 하나. */
export type BundleFile = {
  name: string;
  sizeBytes: number;
  sha256: string;
};

/** 학습 데이터 묶음 하나(TR-01). */
export type ExportBundle = {
  id: string;
  version: number;
  status: BundleStatus;
  sampleCount: number;
  maskCount: number;
  files: BundleFile[];
  totalBytes: number;
  /** 묶음 전체의 체크섬. 다 만들기 전에는 null */
  checksum: string | null;
  /** 실패한 까닭의 부호 */
  errorCode: string | null;
  /** 만드는 중이면 지금의 단계 */
  step: BundleStep | null;
  /** 만드는 중이면 진행 정도(0~1) */
  progress: number | null;
  /** 묶음이 놓인 이 PC의 폴더. 보여 주기만 합니다. */
  folder: string | null;
  createdAt: string;
  finishedAt: string | null;
};

/** 묶음의 목록과 다음에 만들 버전. */
export type BundleBoard = {
  items: ExportBundle[];
  nextVersion: number;
  /** 만드는 중인 묶음이 있는지. 있으면 새로 만들 수 없습니다. */
  isBuilding: boolean;
};

/** 모은 기록을 지운 결과(TR-13). */
export type ClearedRecords = {
  /** 지운 표본의 수(후보, 확정, 제외를 모두) */
  samples: number;
  /** 지운 평가와 고친 답의 수 */
  feedback: number;
  /** 지운 입력 기록의 수 */
  inputs: number;
};
