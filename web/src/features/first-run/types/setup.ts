/**
 * @file setup.ts
 * @description 첫 설정 화면(UI-18)이 다루는 값의 모양입니다. 백엔드(backend/app/schemas/setup.py)와 같습니다.
 * @module features/first-run/types/setup
 */

import type { ModelStatus } from "@/features/models/types/models";

/** 점검 한 줄의 결과: 맞음, 맞지 않음, 알아볼 수 없음. */
export const CHECK_STATES = ["ok", "problem", "unknown"] as const;

export type CheckState = (typeof CHECK_STATES)[number];

/** 음성 서버가 모델을 올린 상태. */
export const SPEECH_MODEL_STATES = [
  "ready",
  "loading",
  "failed",
  "stopped",
  "not_configured",
] as const;

export type SpeechModelState = (typeof SPEECH_MODEL_STATES)[number];

export type OsCheck = {
  /** Windows 11인지 */
  state: CheckState;
  /** 호스트 에이전트가 알린 운영체제 이름. 모르면 null */
  platform: string | null;
  /** 호스트 에이전트가 알린 판 번호. 모르면 null */
  version: string | null;
};

export type PcChecks = {
  os: OsCheck;
  /** 작업 실행기가 잰 GPU 메모리 전체(MB). 재지 못했으면 null */
  gpuTotalMb: number | null;
  /** 일반 모드에서 모델에 쓸 수 있는 예산(MB) */
  gpuBudgetMb: number;
  /** 모델을 두는 디스크의 남은 공간(바이트). 읽지 못했으면 null */
  diskFreeBytes: number | null;
  /** Chrome이 있는지 */
  chrome: CheckState;
};

export type ChatModel = {
  name: string;
  /** 양자화. 적지 않았으면 null */
  quantization: string | null;
  /** 파일의 크기(바이트). 모르면 null */
  sizeBytes: number | null;
  status: ModelStatus;
};

export type SpeechModel = {
  /** 설정에 적힌 모델의 이름 */
  name: string;
  state: SpeechModelState;
};

export type SetupModels = {
  /** 일반 모드의 대화 자리에 꽂힌 모델. 비어 있으면 null */
  chat: ChatModel | null;
  stt: SpeechModel;
  tts: SpeechModel;
  /** 일반 모드의 자리들이 쓰는 GPU 메모리(MB) */
  usedMb: number;
  /** 일반 모드의 예산(MB) */
  budgetMb: number;
};

export type SetupStatus = {
  /** 첫 설정을 마친 시각(ISO 8601). 아직 마치지 않았으면 null */
  completedAt: string | null;
  pc: PcChecks;
  models: SetupModels;
};

/** 첫 설정의 단계. 화면에는 이 순서대로 번호를 붙여 보입니다. */
export const SETUP_STEPS = ["audio", "models", "startup", "confirm"] as const;

export type SetupStep = (typeof SETUP_STEPS)[number];
