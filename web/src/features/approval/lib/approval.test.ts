/**
 * @file approval.test.ts
 * @description 승인 요청 목록과 지난 결정을 읽는 것, 남은 시간과 결정 문구의 계산을 확인합니다.
 * @module features/approval/lib/approval.test
 */

import { describe, expect, it } from "vitest";

import { parseApproval, parsePendingApprovals, parseResolvedApprovals } from "@/features/approval/lib/approvalParse";
import {
  approvalSummary,
  decisionKind,
  formatRemaining,
  remainingSeconds,
} from "@/features/approval/lib/approvalView";
import type { ResolvedApproval } from "@/features/approval/types/approval";

const REQUEST = {
  id: "0b9f8c9e-6c3f-4a55-9a51-0d0f5e1f2a11",
  tool_name: "delete_memory",
  title: "기억 지우기",
  target: "고양이 이름은 보리다",
  impact: "지운 기억은 되돌릴 수 없습니다.",
  detail: null,
  grade: 3,
  grade_reason: null,
  request_channel: "screen",
  request_text: "그 기억 지워 줘",
  status: "pending",
  decided_via: null,
  created_at: "2026-12-01T05:04:00Z",
  expires_at: "2026-12-01T05:05:30Z",
  resolved_at: null,
};
const SERVER_TIME = "2026-12-01T05:04:10Z";
const SERVER_MS = Date.parse(SERVER_TIME);

describe("parsePendingApprovals", () => {
  it("기다리는 요청과 서버와의 시계 차이를 읽는다", () => {
    const receivedAtMs = SERVER_MS - 2500;

    const parsed = parsePendingApprovals({ items: [REQUEST], server_time: SERVER_TIME }, receivedAtMs);

    expect(parsed).toEqual({
      items: [
        {
          id: REQUEST.id,
          title: "기억 지우기",
          target: "고양이 이름은 보리다",
          impact: "지운 기억은 되돌릴 수 없습니다.",
          detail: null,
          grade: 3,
          gradeReason: null,
          requestChannel: "screen",
          createdAt: "2026-12-01T05:04:00Z",
          expiresAtMs: Date.parse("2026-12-01T05:05:30Z"),
        },
      ],
      clockOffsetMs: 2500,
    });
  });

  it("기다리는 요청이 없으면 빈 목록을 읽는다", () => {
    expect(parsePendingApprovals({ items: [], server_time: SERVER_TIME }, SERVER_MS)).toEqual({
      items: [],
      clockOffsetMs: 0,
    });
  });

  it("모양이 다른 요청이 하나라도 있으면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      { items: "none", server_time: SERVER_TIME },
      { items: [REQUEST] },
      { items: [{ ...REQUEST, grade: 1 }], server_time: SERVER_TIME },
      { items: [{ ...REQUEST, request_channel: "mail" }], server_time: SERVER_TIME },
      { items: [{ ...REQUEST, expires_at: "soon" }], server_time: SERVER_TIME },
      { items: [REQUEST, { id: 3 }], server_time: SERVER_TIME },
    ];

    for (const data of cases) {
      expect(parsePendingApprovals(data, SERVER_MS)).toBeNull();
    }
  });
});

describe("remainingSeconds", () => {
  const expiresAtMs = Date.parse("2026-12-01T05:05:30Z");

  it("서버 시각에 맞춰 남은 시간을 올림해 센다", () => {
    // 이 화면의 시계가 서버보다 2.5초 늦습니다.
    expect(remainingSeconds(expiresAtMs, SERVER_MS - 2500, 2500)).toBe(80);
    expect(remainingSeconds(expiresAtMs, SERVER_MS - 2500 + 79_100, 2500)).toBe(1);
  });

  it("시간이 지났으면 0이다", () => {
    expect(remainingSeconds(expiresAtMs, expiresAtMs + 5000, 0)).toBe(0);
  });
});

describe("formatRemaining", () => {
  it("분과 초를 두 자리로 적는다", () => {
    expect(formatRemaining(0)).toBe("00:00");
    expect(formatRemaining(42)).toBe("00:42");
    expect(formatRemaining(72)).toBe("01:12");
    expect(formatRemaining(600)).toBe("10:00");
  });
});

describe("parseResolvedApprovals", () => {
  const RESOLVED = {
    ...REQUEST,
    status: "approved",
    decided_via: "voice",
    resolved_at: "2026-12-01T05:04:40Z",
  };

  it("끝난 요청의 결정과 끝난 때를 읽는다", () => {
    const items = parseResolvedApprovals({ items: [RESOLVED] });

    expect(items).toEqual([
      {
        id: REQUEST.id,
        title: "기억 지우기",
        grade: 3,
        status: "approved",
        decidedVia: "voice",
        resolvedAt: "2026-12-01T05:04:40Z",
      },
    ]);
  });

  it("결정한 길이 없는 시간 초과도 읽는다", () => {
    const items = parseResolvedApprovals({
      items: [{ ...RESOLVED, status: "timed_out", decided_via: null }],
    });

    expect(items?.[0]?.status).toBe("timed_out");
    expect(items?.[0]?.decidedVia).toBeNull();
  });

  it("아직 기다리는 요청이나 모양이 다른 것이 섞이면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      { items: "none" },
      { items: [REQUEST] },
      { items: [{ ...RESOLVED, resolved_at: null }] },
      { items: [{ ...RESOLVED, decided_via: "mail" }] },
      { items: [RESOLVED, { id: 3 }] },
    ];

    for (const data of cases) {
      expect(parseResolvedApprovals(data)).toBeNull();
    }
  });
});

describe("decisionKind", () => {
  const resolved = (
    status: ResolvedApproval["status"],
    decidedVia: ResolvedApproval["decidedVia"],
  ): ResolvedApproval => ({
    id: REQUEST.id,
    title: REQUEST.title,
    grade: 2,
    status,
    decidedVia,
    resolvedAt: "2026-12-01T05:04:40Z",
  });

  it("승인과 거부는 음성과 화면을 가른다", () => {
    expect(decisionKind(resolved("approved", "voice"))).toBe("approvedVoice");
    expect(decisionKind(resolved("approved", "screen"))).toBe("approvedScreen");
    expect(decisionKind(resolved("denied", "voice"))).toBe("deniedVoice");
    expect(decisionKind(resolved("denied", "screen"))).toBe("deniedScreen");
  });

  it("시간 초과와 취소는 길을 따지지 않는다", () => {
    expect(decisionKind(resolved("timed_out", null))).toBe("timedOut");
    expect(decisionKind(resolved("cancelled", null))).toBe("cancelled");
  });
});

describe("approvalSummary", () => {
  it("대상과 영향을 가운뎃점으로 잇고, 없는 것은 뺀다", () => {
    const request = parseApproval(REQUEST);
    if (request === null) {
      throw new Error("시험의 요청을 읽지 못했습니다.");
    }

    expect(approvalSummary(request)).toBe("고양이 이름은 보리다 · 지운 기억은 되돌릴 수 없습니다.");
    expect(approvalSummary({ ...request, impact: null })).toBe("고양이 이름은 보리다");
    expect(approvalSummary({ ...request, target: null, impact: null })).toBeNull();
  });
});
