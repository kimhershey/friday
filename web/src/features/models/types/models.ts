/**
 * @file models.ts
 * @description 모델 창이 다루는 모델 등록부, 자리 배정, 파일 올리기의 타입입니다.
 * @module features/models/types/models
 */

import type { ApiResult } from "@/common/types/api";

export const MODEL_KINDS = [
  "chat",
  "vision",
  "stt",
  "tts",
  "wake_word",
  "embedding",
  "adapter",
] as const;

export type ModelKind = (typeof MODEL_KINDS)[number];

export const MODEL_FORMATS = ["gguf", "safetensors", "onnx"] as const;

export type ModelFormat = (typeof MODEL_FORMATS)[number];

export const MODEL_STATUSES = ["importing", "verifying", "available", "failed", "archived"] as const;

export type ModelStatus = (typeof MODEL_STATUSES)[number];

/** 자리 배정을 보고 고치는 GPU 운영 모드. 모델 창은 일반 모드를 다룹니다. */
export const OPERATING_MODES = ["normal", "yield", "minimal"] as const;

export type OperatingMode = (typeof OPERATING_MODES)[number];

/** 모델에 할 수 있는 동작. API 경로의 마지막 조각으로 씁니다. */
export const MODEL_ACTIONS = ["cancel-import", "archive", "restore"] as const;

export type ModelAction = (typeof MODEL_ACTIONS)[number];

/** 가져오기 작업의 진행. 화면의 "검증 중 5 / 7"을 만듭니다. */
export type ImportProgress = {
  /** 지금 단계의 순번(1부터). 아직 기다리는 중이면 0 */
  stepNumber: number;
  stepCount: number;
  cancelRequested: boolean;
};

/** 등록부의 모델 하나. */
export type ModelItem = {
  id: string;
  name: string;
  kind: ModelKind;
  modelFormat: ModelFormat;
  quantization: string | null;
  sizeBytes: number | null;
  status: ModelStatus;
  /** 실패한 까닭의 코드 */
  statusDetail: string | null;
  importProgress: ImportProgress | null;
  /** 어느 자리에든 꽂혀 있는지. 꽂혀 있으면 보관하거나 지울 수 없습니다. */
  isInUse: boolean;
  /** 어댑터일 때, 함께 올리는 바탕 모델의 번호. 없으면 null */
  baseModelId: string | null;
};

/** 자리 하나. */
export type SlotRow = {
  name: string;
  /** 이 자리에 꽂을 수 있는 모델의 종류 */
  kinds: ModelKind[];
  usesGpu: boolean;
  /** 비워 두면 모델을 함께 쓰는 자리 */
  sharesWith: string | null;
  /** 이 자리에 직접 꽂은 모델 */
  modelId: string | null;
  /** 이 자리가 더 쓰는 GPU 메모리(MB) */
  memoryMb: number;
};

/** 자리 배정 묶음과 GPU 메모리 셈. */
export type SlotBoard = {
  totalMb: number;
  budgetMb: number;
  usedMb: number;
  remainingMb: number;
  overMb: number;
  isWithinBudget: boolean;
  slots: SlotRow[];
};

/** 자리 이름과 꽂을 모델. 비우려면 null */
export type SlotAssignments = Readonly<Record<string, string | null>>;

/** 올리기 표. 이 표로 백엔드에 파일을 한 번 올릴 수 있습니다(IF-10). */
export type UploadTicket = {
  modelId: string;
  /** 파일을 PUT으로 올릴 주소 */
  uploadUrl: string;
  /** 한 번 쓰고 버리는 표. 어디에도 저장하지 않습니다. */
  token: string;
};

/** 가져올 모델에 대해 적어 내는 값. */
export type ImportRequest = {
  name: string;
  kind: ModelKind;
  modelFormat: ModelFormat;
  licenseName: string | null;
  /** PC 밖에서 학습한 결과물인지 */
  externalTraining: boolean;
  /** 학습에 쓴 묶음의 버전(예: "v3"). 적지 않으면 null */
  datasetVersion: string | null;
  /** GGUF 어댑터를 얹을 바탕 모델의 번호. 어댑터가 아니면 null */
  baseModelId: string | null;
  file: File;
};

/** 브라우저가 웹 서버를 부른 결과. 실패하면 오류 코드와 딸린 값을 담습니다. */
export type ModelsResult<T> = ApiResult<T>;
