/**
 * @file job.ts
 * @description 작업 창(FW-04)의 타입 — 작업 큐의 작업 하나와 그 진행 기록입니다. 낱말은 백엔드(backend/app/schemas/jobs.py)와 같습니다.
 * @module features/jobs/types/job
 */

/** 작업의 종류. 작업 실행기의 처리기와 짝을 이룹니다. */
export const JOB_KINDS = [
  "model_import",
  "dataset_export",
  "model_eval",
  "auto_score",
  "backup",
] as const;

export type JobKind = (typeof JOB_KINDS)[number];

/** 작업의 상태. */
export const JOB_STATUSES = ["queued", "running", "succeeded", "failed", "cancelled"] as const;

export type JobStatus = (typeof JOB_STATUSES)[number];

/** 진행 기록의 종류. */
export const JOB_EVENT_KINDS = ["step", "log", "finished"] as const;

export type JobEventKind = (typeof JOB_EVENT_KINDS)[number];

export type Job = {
  /** 작업 번호 */
  id: string;
  kind: JobKind;
  status: JobStatus;
  /** 지금 하고 있는(끝났으면 마지막으로 한) 단계의 이름. 시작 전이면 null */
  step: string | null;
  /** 그 단계의 순번(1부터). 시작 전이면 0 */
  stepNumber: number;
  /** 이 종류의 작업이 거치는 단계의 수 */
  stepCount: number;
  /** 진행 정도(0~1). 모르면 null */
  progress: number | null;
  /** 취소를 요청해 두었는지 */
  isCancelRequested: boolean;
  /** 실패한 이유의 부호. 실패하지 않았으면 null */
  errorCode: string | null;
  /** 등록한 때(ISO 8601) */
  createdAt: string;
  /** 시작한 때(ISO 8601). 아직이면 null */
  startedAt: string | null;
  /** 끝난 때(ISO 8601). 아직이면 null */
  finishedAt: string | null;
};

export type JobBoard = {
  /** 작업. 끝나지 않은 것이 앞에 옵니다. */
  items: Job[];
  /** 기다리거나 실행 중인 작업의 수 */
  unfinishedCount: number;
};

export type JobEvent = {
  /** 기록 번호. 적힌 순서입니다. */
  id: number;
  kind: JobEventKind;
  /** 단계 기록이면 단계의 이름, 끝남 기록이면 끝난 상태, 알림이면 처리기가 적은 글 */
  message: string;
  /** 적은 때(ISO 8601) */
  createdAt: string;
};

export type JobDetail = {
  job: Job;
  /** 진행 기록(적힌 순서) */
  events: JobEvent[];
};

/** 작업의 자세한 내용을 볼 수 있는 기능 창(가져오기와 평가는 모델, 묶음과 자동 점수는 학습 데이터, 백업은 설정). */
export type JobRelatedWindow = "models" | "trainingData" | "settings";
