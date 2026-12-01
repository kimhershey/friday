/**
 * @file sources.test.ts
 * @description 출처 목록을 읽는 규칙과 사이트 이름을 뽑는 규칙을 확인합니다.
 * @module features/chat/lib/sources.test
 */

import { describe, expect, it } from "vitest";

import { parseSources, sourceHost } from "@/features/chat/lib/sources";

describe("parseSources", () => {
  it("제목과 웹 주소가 있는 출처를 순서대로 읽는다", () => {
    const data = [
      { title: "서울 날씨 - 기상청", url: "https://www.weather.go.kr/w/index.do" },
      { title: "내일 한파", url: "http://news.example.org/a/1" },
    ];

    expect(parseSources(data)).toEqual(data);
  });

  it("웹 주소가 아닌 것은 링크로 걸지 않도록 뺀다", () => {
    const data = [
      { title: "눌러 보세요", url: "javascript:alert(1)" },
      { title: "내 파일", url: "file:///C:/secret.txt" },
      { title: "주소 아님", url: "여기" },
      { title: "진짜", url: "https://example.org/" },
    ];

    expect(parseSources(data)).toEqual([{ title: "진짜", url: "https://example.org/" }]);
  });

  it("모양이 다른 값은 빈 목록으로 읽는다", () => {
    expect(parseSources(undefined)).toEqual([]);
    expect(parseSources({ title: "하나", url: "https://example.org/" })).toEqual([]);
    expect(parseSources([{ title: 3, url: "https://example.org/" }, null])).toEqual([]);
  });
});

describe("sourceHost", () => {
  it("주소에서 www를 뗀 사이트 이름을 뽑는다", () => {
    expect(sourceHost("https://www.weather.go.kr/w/index.do")).toBe("weather.go.kr");
    expect(sourceHost("https://news.example.org:8443/a/1?x=1")).toBe("news.example.org");
  });

  it("주소가 아니면 받은 글을 그대로 돌려준다", () => {
    expect(sourceHost("여기")).toBe("여기");
  });
});
