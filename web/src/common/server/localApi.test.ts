/**
 * @file localApi.test.ts
 * @description API 경로가 요청 내용과 경로의 값을 확인하는 방법을 확인합니다.
 * @module common/server/localApi.test
 */

import { describe, expect, it } from "vitest";

import { InvalidRequestError, readJsonObject, requireOneOf, requireUuid } from "@/common/server/localApi";

/**
 * JSON 내용을 담은 POST 요청을 만듭니다.
 * @param {string} body - 요청 내용
 * @returns {Request} 요청
 */
function postOf(body: string): Request {
  return new Request("http://127.0.0.1:3000/api/x", { method: "POST", body });
}

describe("readJsonObject", () => {
  it("JSON 객체를 읽는다", async () => {
    await expect(readJsonObject(postOf('{"text":"안녕"}'))).resolves.toEqual({ text: "안녕" });
  });

  it("객체가 아니거나 JSON이 아니면 받지 않는다", async () => {
    await expect(readJsonObject(postOf("[1,2]"))).rejects.toBeInstanceOf(InvalidRequestError);
    await expect(readJsonObject(postOf("not json"))).rejects.toBeInstanceOf(InvalidRequestError);
  });

  it("너무 큰 내용은 받지 않는다", async () => {
    const large = JSON.stringify({ text: "가".repeat(300_000) });

    await expect(readJsonObject(postOf(large))).rejects.toBeInstanceOf(InvalidRequestError);
  });
});

describe("requireUuid", () => {
  it("UUID 모양만 받고 소문자로 돌려준다", () => {
    expect(requireUuid("11111111-1111-4111-8111-11111111AAAA")).toBe("11111111-1111-4111-8111-11111111aaaa");
    expect(() => requireUuid("../health")).toThrow(InvalidRequestError);
    expect(() => requireUuid("1111")).toThrow(InvalidRequestError);
  });
});

describe("requireOneOf", () => {
  it("목록에 있는 낱말만 받는다", () => {
    expect(requireOneOf("archive", ["archive", "restore"] as const)).toBe("archive");
    expect(() => requireOneOf("delete", ["archive", "restore"] as const)).toThrow(InvalidRequestError);
  });
});
