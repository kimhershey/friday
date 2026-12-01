/**
 * @file activity.test.ts
 * @description 활동 기록의 질의 만들기와 확인, 목록 읽기, 화면에 보일 값의 계산을 확인합니다.
 * @module features/activity/lib/activity.test
 */

import { describe, expect, it } from "vitest";

import { parseActivity, parseActivityPage } from "@/features/activity/lib/activityParse";
import {
  ACTIVITY_PAGE_SIZE,
  buildActivityQuery,
  RECENT_ACTIVITY_COUNT,
  sanitizeActivityQuery,
} from "@/features/activity/lib/activityQuery";
import {
  activityHeadline,
  approvalWay,
  formatActivityMinute,
  formatActivityTime,
  formatSeconds,
  resultTone,
  wasApproved,
} from "@/features/activity/lib/activityView";
import {
  DEFAULT_ACTIVITY_FILTERS,
  type Activity,
  type ActivityFilters,
} from "@/features/activity/types/activity";

const NOW = new Date(2026, 11, 1, 14, 5, 12);

const RAW = {
  id: "0b0f4c62-8d0e-4c53-9d53-1f2f7c2f1a11",
  turn_id: "t1",
  conversation_id: null,
  tool_name: "run_shell",
  title: "셸 명령",
  target: null,
  detail: "git status",
  arguments: { command: "git status" },
  location: "host_agent",
  base_grade: 2,
  grade: 2,
  grade_reasons: [],
  request_channel: "screen",
  request_text: "앱 저장소 상태 알려 줘",
  approval_status: "approved",
  approval_channel: "screen",
  outcome: "succeeded",
  result_summary: "바뀐 파일 3개",
  duration_ms: 420,
  created_at: "2026-12-01T04:31:07Z",
};

/**
 * 조건의 일부만 바꾼 거르기 조건을 만듭니다.
 * @param {Partial<ActivityFilters>} patch - 바꿀 항목
 * @returns {ActivityFilters} 거르기 조건
 */
function filters(patch: Partial<ActivityFilters>): ActivityFilters {
  return { ...DEFAULT_ACTIVITY_FILTERS, ...patch };
}

/**
 * 읽은 기록을 내줍니다. 읽지 못하면 테스트가 실패합니다.
 * @param {Record<string, unknown>} patch - 원본에서 바꿀 항목
 * @returns {Activity} 읽은 기록
 */
function activity(patch: Record<string, unknown> = {}): Activity {
  const parsed = parseActivity({ ...RAW, ...patch });
  if (parsed === null) {
    throw new Error("기록을 읽지 못했습니다");
  }
  return parsed;
}

describe("buildActivityQuery", () => {
  it("asks for today's records by default", () => {
    const query = buildActivityQuery(DEFAULT_ACTIVITY_FILTERS, 0, NOW);

    expect(query.get("since")).toBe(new Date(2026, 11, 1).toISOString());
    expect(query.get("until")).toBeNull();
    expect(query.get("limit")).toBe(String(ACTIVITY_PAGE_SIZE));
    expect(query.get("offset")).toBe("0");
    expect(query.has("q")).toBe(false);
    expect(query.has("outcome")).toBe(false);
  });

  it("counts today as one of the last seven days", () => {
    const query = buildActivityQuery(filters({ period: "week" }), 0, NOW);

    expect(query.get("since")).toBe(new Date(2026, 10, 25).toISOString());
  });

  it("includes the whole last day of a custom range", () => {
    const custom = filters({ period: "custom", fromDate: "2026-11-28", toDate: "2026-11-30" });
    const query = buildActivityQuery(custom, 0, NOW);

    expect(query.get("since")).toBe(new Date(2026, 10, 28).toISOString());
    expect(query.get("until")).toBe(new Date(2026, 11, 1).toISOString());
  });

  it("leaves an unfinished custom range open", () => {
    const query = buildActivityQuery(filters({ period: "custom", fromDate: "어제" }), 0, NOW);

    expect(query.has("since")).toBe(false);
    expect(query.has("until")).toBe(false);
  });

  it("maps each choice to the words of the API", () => {
    const chosen = filters({
      text: "  셸  ",
      result: "failed",
      approval: "timed_out",
      grade: "direct",
    });
    const query = buildActivityQuery(chosen, 50, NOW);

    expect(query.get("q")).toBe("셸");
    expect(query.getAll("outcome")).toEqual(["failed", "timed_out", "invalid"]);
    expect(query.getAll("approval")).toEqual(["timed_out"]);
    expect(query.getAll("grade")).toEqual(["0", "1"]);
    expect(query.get("offset")).toBe("50");
  });

  it("asks for only as many as the recent panel shows when a count is given", () => {
    const query = buildActivityQuery(DEFAULT_ACTIVITY_FILTERS, 0, NOW, RECENT_ACTIVITY_COUNT);

    expect(query.get("limit")).toBe("3");
    expect(query.get("since")).toBe(new Date(2026, 11, 1).toISOString());
    expect(sanitizeActivityQuery(query)?.get("limit")).toBe("3");
  });
});

describe("sanitizeActivityQuery", () => {
  it("keeps what the window sends", () => {
    const built = buildActivityQuery(filters({ text: "셸", result: "denied" }), 50, NOW);

    const kept = sanitizeActivityQuery(built);

    // 항목의 순서는 달라도 됩니다.
    expect(kept).not.toBeNull();
    expect([...(kept ?? []).entries()].sort()).toEqual([...built.entries()].sort());
  });

  it("drops items it does not know", () => {
    const received = new URLSearchParams("limit=10&admin=1&sort=asc");

    expect(sanitizeActivityQuery(received)?.toString()).toBe("limit=10");
  });

  it.each([
    "outcome=deleted",
    "approval=maybe",
    "grade=5",
    "grade=-1",
    "limit=0",
    "limit=201",
    "limit=ten",
    "offset=-1",
    "since=yesterday",
    `q=${"가".repeat(201)}`,
  ])("refuses %s", (queryText) => {
    expect(sanitizeActivityQuery(new URLSearchParams(queryText))).toBeNull();
  });
});

describe("parseActivityPage", () => {
  it("reads a page of records", () => {
    const page = parseActivityPage({ items: [RAW], total: 7 });

    expect(page?.total).toBe(7);
    expect(page?.items[0]).toMatchObject({
      title: "셸 명령",
      detail: "git status",
      grade: 2,
      requestChannel: "screen",
      approvalStatus: "approved",
      approvalChannel: "screen",
      outcome: "succeeded",
      durationMs: 420,
    });
  });

  it("reads a record that needed no approval", () => {
    const parsed = activity({ approval_status: null, approval_channel: null, duration_ms: null });

    expect(parsed.approvalStatus).toBeNull();
    expect(parsed.approvalChannel).toBeNull();
    expect(parsed.durationMs).toBeNull();
  });

  it.each([
    { ...RAW, outcome: "vanished" },
    { ...RAW, request_channel: "telepathy" },
    { ...RAW, grade: "2" },
    { ...RAW, title: undefined },
  ])("refuses the whole page when one record is malformed", (broken) => {
    expect(parseActivityPage({ items: [RAW, broken], total: 2 })).toBeNull();
  });

  it("refuses a page without a total", () => {
    expect(parseActivityPage({ items: [] })).toBeNull();
  });
});

describe("activity view", () => {
  it("shows the target next to the action", () => {
    expect(activityHeadline(activity())).toBe("셸 명령");
    expect(activityHeadline(activity({ title: "파일 찾기", target: "다운로드 폴더" }))).toBe(
      "파일 찾기 · 다운로드 폴더",
    );
  });

  it("tells how the approval went", () => {
    expect(approvalWay(activity())).toBe("approvedScreen");
    expect(approvalWay(activity({ approval_channel: "voice" }))).toBe("approvedVoice");
    expect(approvalWay(activity({ approval_status: "denied", approval_channel: "voice" }))).toBe(
      "deniedVoice",
    );
    expect(approvalWay(activity({ approval_status: "timed_out", approval_channel: null }))).toBe(
      "timedOut",
    );
    expect(approvalWay(activity({ approval_status: "cancelled", approval_channel: null }))).toBe(
      "cancelled",
    );
  });

  it("tells a forbidden action from one that needed no approval", () => {
    const unasked = { approval_status: null, approval_channel: null };

    expect(approvalWay(activity({ ...unasked, outcome: "refused" }))).toBe("refused");
    expect(approvalWay(activity(unasked))).toBe("none");
  });

  it("marks only approved records as approved", () => {
    expect(wasApproved(activity())).toBe(true);
    expect(wasApproved(activity({ approval_status: "denied" }))).toBe(false);
    expect(wasApproved(activity({ approval_status: null }))).toBe(false);
  });

  it("colors results by how they ended", () => {
    expect(resultTone("succeeded")).toBe("ok");
    expect(resultTone("denied")).toBe("bad");
    expect(resultTone("refused")).toBe("bad");
    expect(resultTone("approval_timed_out")).toBe("muted");
  });

  it("writes the time with seconds, and with the date when asked", () => {
    const iso = new Date(2026, 11, 1, 13, 31, 7).toISOString();

    expect(formatActivityTime(iso, "ko", false)).toBe("13:31:07");
    expect(formatActivityTime(iso, "ko", true)).toContain("13:31");
    expect(formatActivityTime(iso, "ko", true)).toContain("12");
    expect(formatActivityTime("어제", "ko", false)).toBe("");
  });

  it("writes the hour and minute for the recent panel", () => {
    const iso = new Date(2026, 11, 1, 9, 5, 59).toISOString();

    expect(formatActivityMinute(iso, "ko")).toBe("09:05");
    expect(formatActivityMinute("어제", "ko")).toBe("");
  });

  it("writes the duration in seconds with one decimal", () => {
    expect(formatSeconds(420, "ko")).toBe("0.4");
    expect(formatSeconds(12_345, "ko")).toBe("12.3");
    expect(formatSeconds(-5, "ko")).toBe("0.0");
  });
});
