/**
 * @file approval.test.ts
 * @description 승인 요청 목록을 읽는 것과 남은 시간의 계산을 확인합니다.
 * @module features/approval/lib/approval.test
 */

import { describe, expect, it } from "vitest";

import { parsePendingApprovals } from "@/features/approval/lib/approvalParse";
import { formatRemaining, remainingSeconds } from "@/features/approval/lib/approvalView";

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
