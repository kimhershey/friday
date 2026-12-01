/**
 * @file loopbackGuard.test.ts
 * @description 이 PC 안의 같은 출처에서 온 요청만 받는지 확인합니다(NF-08).
 * @module common/server/loopbackGuard.test
 */

import { describe, expect, it } from "vitest";

import { checkLocalRequest, isLoopbackHostname } from "@/common/server/loopbackGuard";

const API = { requireSameOrigin: true };
const PAGE = { requireSameOrigin: false };

/**
 * 머리말 묶음을 만듭니다.
 * @param {Record<string, string>} values - 머리말 이름과 값
 * @returns {Headers} 머리말
 */
function headersOf(values: Record<string, string>): Headers {
  return new Headers(values);
}

describe("isLoopbackHostname", () => {
  it.each(["127.0.0.1", "localhost", "LOCALHOST", "::1", "[::1]"])("%s 는 이 PC", (hostname) => {
    expect(isLoopbackHostname(hostname)).toBe(true);
  });

  it.each(["192.168.0.10", "0.0.0.0", "example.com", "127.0.0.1.example.com", ""])(
    "%s 는 이 PC가 아님",
    (hostname) => {
      expect(isLoopbackHostname(hostname)).toBe(false);
    },
  );
});

describe("checkLocalRequest", () => {
  it("이 PC의 이름으로 온 요청을 받는다", () => {
    expect(checkLocalRequest(headersOf({ host: "127.0.0.1:3000" }), API)).toEqual({
      isAllowed: true,
    });
    expect(checkLocalRequest(headersOf({ host: "[::1]:3000" }), API)).toEqual({ isAllowed: true });
  });

  it("Host가 없거나 다른 이름이면 막는다", () => {
    expect(checkLocalRequest(headersOf({}), PAGE)).toEqual({ isAllowed: false, reason: "host" });
    // 다른 이름이 이 PC의 포트를 가리키게 한 경우(DNS rebinding).
    expect(checkLocalRequest(headersOf({ host: "evil.example:3000" }), PAGE)).toEqual({
      isAllowed: false,
      reason: "host",
    });
  });

  it("같은 출처의 요청을 받는다", () => {
    const headers = headersOf({
      host: "127.0.0.1:3000",
      origin: "http://127.0.0.1:3000",
      "sec-fetch-site": "same-origin",
    });

    expect(checkLocalRequest(headers, API)).toEqual({ isAllowed: true });
  });

  it("다른 사이트나 이 PC의 다른 포트에서 온 API 요청을 막는다", () => {
    const fromOtherSite = headersOf({ host: "127.0.0.1:3000", origin: "https://evil.example" });
    const fromOtherPort = headersOf({ host: "127.0.0.1:3000", origin: "http://127.0.0.1:5173" });
    const opaqueOrigin = headersOf({ host: "127.0.0.1:3000", origin: "null" });

    expect(checkLocalRequest(fromOtherSite, API)).toEqual({ isAllowed: false, reason: "origin" });
    expect(checkLocalRequest(fromOtherPort, API)).toEqual({ isAllowed: false, reason: "origin" });
    expect(checkLocalRequest(opaqueOrigin, API)).toEqual({ isAllowed: false, reason: "origin" });
  });

  it("브라우저가 다른 사이트의 요청이라고 알리면 막는다", () => {
    const crossSite = headersOf({ host: "127.0.0.1:3000", "sec-fetch-site": "cross-site" });
    const sameSite = headersOf({ host: "127.0.0.1:3000", "sec-fetch-site": "same-site" });

    expect(checkLocalRequest(crossSite, API)).toEqual({ isAllowed: false, reason: "fetch_site" });
    expect(checkLocalRequest(sameSite, API)).toEqual({ isAllowed: false, reason: "fetch_site" });
  });

  it("화면 요청은 Host만 확인한다", () => {
    const headers = headersOf({ host: "localhost:3000", "sec-fetch-site": "cross-site" });

    expect(checkLocalRequest(headers, PAGE)).toEqual({ isAllowed: true });
  });
});
