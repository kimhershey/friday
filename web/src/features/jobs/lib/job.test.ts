/**
 * @file job.test.ts
 * @description 작업 창의 읽기와 계산 — 백엔드가 준 값의 모양 확인, 진행 중과 끝난 작업 나누기, 걸린 시간과 진행 막대를 확인합니다.
 * @module features/jobs/lib/job.test
 */

import { describe, expect, it } from "vitest";

import { parseJob, parseJobBoard, parseJobDetail } from "@/features/jobs/lib/jobParse";
import {
  canCancel,
  elapsedSeconds,
  formatDuration,
  formatMoment,
  isFinished,
  progressPercent,
  relatedWindowOf,
  splitJobs,
} from "@/features/jobs/lib/jobView";
import type { Job } from "@/features/jobs/types/job";

const RAW_JOB = {
  id: "0b0e0a52-5a0e-4a53-9a43-0e3f5b6a7c81",
  kind: "backup",
  status: "running",
  step: "collect",
  step_number: 2,
  step_count: 4,
  progress: null,
  is_cancel_requested: false,
  error_code: null,
  created_at: "2026-12-06T04:00:00Z",
  started_at: "2026-12-06T04:00:05Z",
  finished_at: null,
};

/** 시험에 쓸 작업을 만듭니다. 적은 항목만 바꿉니다. */
function buildJob(patch: Partial<Job> = {}): Job {
  const job = parseJob(RAW_JOB);
  if (job === null) {
    throw new Error("the sample job must parse");
  }
  return { ...job, ...patch };
}

describe("parseJob", () => {
  it("reads a job in the backend's words", () => {
    expect(parseJob(RAW_JOB)).toEqual({
      id: RAW_JOB.id,
      kind: "backup",
      status: "running",
      step: "collect",
      stepNumber: 2,
      stepCount: 4,
      progress: null,
      isCancelRequested: false,
      errorCode: null,
      createdAt: "2026-12-06T04:00:00Z",
      startedAt: "2026-12-06T04:00:05Z",
      finishedAt: null,
    });
  });

  it.each([
    ["an unknown kind", { ...RAW_JOB, kind: "training" }],
    ["an unknown status", { ...RAW_JOB, status: "paused" }],
    ["a missing step count", { ...RAW_JOB, step_count: undefined }],
    ["a numeric step", { ...RAW_JOB, step: 2 }],
    ["a text progress", { ...RAW_JOB, progress: "half" }],
  ])("does not accept %s", (_name, raw) => {
    expect(parseJob(raw)).toBeNull();
  });
});

describe("parseJobBoard", () => {
  it("reads the list and the unfinished count", () => {
    const board = parseJobBoard({ items: [RAW_JOB], unfinished_count: 1 });

    expect(board?.unfinishedCount).toBe(1);
    expect(board?.items).toHaveLength(1);
  });

  it("does not accept a list with a broken job", () => {
    expect(parseJobBoard({ items: [RAW_JOB, { id: 1 }], unfinished_count: 1 })).toBeNull();
    expect(parseJobBoard({ items: [RAW_JOB] })).toBeNull();
  });
});

describe("parseJobDetail", () => {
  it("reads a job with its record", () => {
    const detail = parseJobDetail({
      job: RAW_JOB,
      events: [
        { id: 1, kind: "step", message: "dump", created_at: "2026-12-06T04:00:05Z" },
        { id: 2, kind: "log", message: "파일 3개", created_at: "2026-12-06T04:00:07Z" },
      ],
    });

    expect(detail?.events.map((event) => event.kind)).toEqual(["step", "log"]);
    expect(detail?.events[1]).toEqual({
      id: 2,
      kind: "log",
      message: "파일 3개",
      createdAt: "2026-12-06T04:00:07Z",
    });
  });

  it("does not accept a record of an unknown kind", () => {
    const events = [{ id: 1, kind: "note", message: "x", created_at: "2026-12-06T04:00:05Z" }];

    expect(parseJobDetail({ job: RAW_JOB, events })).toBeNull();
  });
});

describe("splitJobs", () => {
  it("separates waiting and running jobs from finished ones, keeping the order", () => {
    const jobs = [
      buildJob({ id: "a", status: "running" }),
      buildJob({ id: "b", status: "queued" }),
      buildJob({ id: "c", status: "failed" }),
      buildJob({ id: "d", status: "succeeded" }),
      buildJob({ id: "e", status: "cancelled" }),
    ];

    const { running, finished } = splitJobs(jobs);

    expect(running.map((job) => job.id)).toEqual(["a", "b"]);
    expect(finished.map((job) => job.id)).toEqual(["c", "d", "e"]);
    expect(finished.every(isFinished)).toBe(true);
  });
});

describe("canCancel", () => {
  it("allows a waiting or running job once", () => {
    expect(canCancel(buildJob({ status: "queued" }))).toBe(true);
    expect(canCancel(buildJob({ status: "running" }))).toBe(true);
    expect(canCancel(buildJob({ status: "running", isCancelRequested: true }))).toBe(false);
    expect(canCancel(buildJob({ status: "succeeded" }))).toBe(false);
  });
});

describe("elapsedSeconds", () => {
  const now = new Date("2026-12-06T04:04:17Z");

  it("counts up to now while the job runs", () => {
    expect(elapsedSeconds(buildJob(), now)).toBe(252);
  });

  it("counts up to the end once the job has finished", () => {
    const job = buildJob({ status: "succeeded", finishedAt: "2026-12-06T04:02:20Z" });

    expect(elapsedSeconds(job, now)).toBe(135);
  });

  it("has no time for a job that never started", () => {
    expect(elapsedSeconds(buildJob({ status: "queued", startedAt: null }), now)).toBeNull();
  });

  it("never goes below zero when the clocks disagree", () => {
    expect(elapsedSeconds(buildJob(), new Date("2026-12-06T04:00:00Z"))).toBe(0);
  });
});

describe("formatDuration", () => {
  it.each([
    [0, "00:00"],
    [252, "04:12"],
    [3599, "59:59"],
    [3725, "01:02:05"],
  ])("writes %i seconds as %s", (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text);
  });
});

describe("progressPercent", () => {
  it("uses the reported progress when there is one", () => {
    expect(progressPercent(buildJob({ progress: 0.42 }))).toBe(42);
    expect(progressPercent(buildJob({ progress: 1.7 }))).toBe(100);
  });

  it("falls back to the step number", () => {
    expect(progressPercent(buildJob({ progress: null, stepNumber: 2, stepCount: 4 }))).toBe(50);
    expect(progressPercent(buildJob({ progress: null, stepNumber: 0, stepCount: 0 }))).toBe(0);
  });
});

describe("formatMoment", () => {
  const now = new Date(2026, 11, 6, 15, 0);

  it("writes only the time for today and adds the date otherwise", () => {
    const today = formatMoment(new Date(2026, 11, 6, 13, 42).toISOString(), now, "ko");
    const yesterday = formatMoment(new Date(2026, 11, 5, 13, 42).toISOString(), now, "ko");

    expect(today).toBe("13:42");
    expect(yesterday).toContain("13:42");
    expect(yesterday).toContain("12");
    expect(yesterday).toContain("5");
  });

  it("writes nothing for a broken time", () => {
    expect(formatMoment("soon", now, "ko")).toBe("");
  });
});

describe("relatedWindowOf", () => {
  it("points each kind at the window that made the job", () => {
    expect(relatedWindowOf("model_import")).toBe("models");
    expect(relatedWindowOf("model_eval")).toBe("models");
    expect(relatedWindowOf("dataset_export")).toBe("trainingData");
    expect(relatedWindowOf("auto_score")).toBe("trainingData");
    expect(relatedWindowOf("backup")).toBe("settings");
  });
});
