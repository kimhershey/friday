/**
 * @file systemStatus.test.ts
 * @description 백엔드의 답을 시스템 판의 상태로 바꾸는 계산을 확인합니다.
 * @module features/hud/lib/systemStatus.test
 */

import { describe, expect, it } from "vitest";

import type { BackendResult } from "@/common/types/backend";
import {
  buildSystemStatus,
  parseSystemStatus,
  summarizeSystemStatus,
} from "@/features/hud/lib/systemStatus";

const CHECKED_AT = new Date("2026-12-01T00:00:00.000Z");

/** 시스템 개요를 읽지 못한 경우. 구성 요소의 상태만 보는 테스트에 씁니다. */
const NO_OVERVIEW: BackendResult = { kind: "unreachable" };

/**
 * 구성 요소 이름과 상태를 한눈에 보기 쉬운 모양으로 바꿉니다.
 * @param {ReturnType<typeof buildSystemStatus>} status - 구성 요소별 상태
 * @returns {Record<string, string>} 이름과 상태
 */
function statesOf(status: ReturnType<typeof buildSystemStatus>): Record<string, string> {
  return Object.fromEntries(status.components.map((component) => [component.id, component.state]));
}

describe("buildSystemStatus", () => {
  it("백엔드의 답을 구성 요소별 상태로 옮긴다", () => {
    const result = { kind: "ok", data: { status: "down", database: "ok", host_agent: "down" } } as const;

    const status = buildSystemStatus(result, NO_OVERVIEW, CHECKED_AT);

    expect(status.checkedAt).toBe("2026-12-01T00:00:00.000Z");
    expect(statesOf(status)).toEqual({ web: "ok", backend: "ok", database: "ok", hostAgent: "down" });
  });

  it.each([
    ["online", "online"],
    ["offline", "offline"],
    ["unknown", "unknown"],
    // 인터넷 상태가 없거나 모르는 값이어도 구성 요소의 상태는 그대로 읽는다.
    [undefined, "unknown"],
    ["fast", "unknown"],
  ])("인터넷 상태 %j 를 %s 로 옮긴다", (internet, expected) => {
    const data = { status: "ok", database: "ok", host_agent: "ok", internet };

    const status = buildSystemStatus({ kind: "ok", data }, NO_OVERVIEW, CHECKED_AT);

    expect(status.internet).toBe(expected);
    expect(statesOf(status).database).toBe("ok");
  });

  it("백엔드에 닿지 못하면 인터넷도 알 수 없다", () => {
    expect(buildSystemStatus({ kind: "unreachable" }, NO_OVERVIEW, CHECKED_AT).internet).toBe("unknown");
  });

  it("백엔드에 닿지 못하면 백엔드는 멈춤, 그 뒤는 확인 안 됨", () => {
    const status = buildSystemStatus({ kind: "unreachable" }, NO_OVERVIEW, CHECKED_AT);

    expect(statesOf(status)).toEqual({
      web: "ok",
      backend: "down",
      database: "unknown",
      hostAgent: "unknown",
    });
  });

  it("백엔드가 거절하거나 모르는 모양으로 답하면 확인 안 됨", () => {
    const rejected = buildSystemStatus({ kind: "rejected", status: 401 }, NO_OVERVIEW, CHECKED_AT);
    const malformed = buildSystemStatus(
      { kind: "ok", data: { database: "great" } },
      NO_OVERVIEW,
      CHECKED_AT,
    );

    expect(statesOf(rejected).backend).toBe("unknown");
    expect(statesOf(malformed).backend).toBe("unknown");
  });
});

describe("parseSystemStatus", () => {
  it("웹 서버의 답을 읽는다", () => {
    const status = buildSystemStatus({ kind: "unreachable" }, NO_OVERVIEW, CHECKED_AT);

    expect(parseSystemStatus(JSON.parse(JSON.stringify(status)))).toEqual(status);
  });

  it("인터넷 상태를 함께 읽는다", () => {
    const data = { status: "ok", database: "ok", host_agent: "ok", internet: "offline" };
    const status = buildSystemStatus({ kind: "ok", data }, NO_OVERVIEW, CHECKED_AT);

    expect(parseSystemStatus(JSON.parse(JSON.stringify(status)))?.internet).toBe("offline");
  });

  it.each([
    null,
    "ok",
    {},
    { checkedAt: 1, components: [] },
    { checkedAt: "2026-12-01T00:00:00.000Z", components: [{ id: "gpu", state: "ok" }] },
    { checkedAt: "2026-12-01T00:00:00.000Z", components: [{ id: "web", state: "fine" }] },
  ])("모양이 다른 답은 버린다: %j", (data) => {
    expect(parseSystemStatus(data)).toBeNull();
  });
});

describe("summarizeSystemStatus", () => {
  it("정상인 수와 확인이 필요한 수를 센다", () => {
    const allOk = buildSystemStatus(
      { kind: "ok", data: { database: "ok", host_agent: "ok" } },
      NO_OVERVIEW,
      CHECKED_AT,
    );
    const backendDown = buildSystemStatus({ kind: "unreachable" }, NO_OVERVIEW, CHECKED_AT);

    expect(summarizeSystemStatus(allOk)).toEqual({
      okCount: 4,
      totalCount: 4,
      attentionCount: 0,
      isAllOk: true,
    });
    expect(summarizeSystemStatus(backendDown)).toEqual({
      okCount: 1,
      totalCount: 4,
      attentionCount: 3,
      isAllOk: false,
    });
  });
});
