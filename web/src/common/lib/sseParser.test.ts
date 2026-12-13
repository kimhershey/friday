/**
 * @file sseParser.test.ts
 * @description 사건 스트림의 글을 사건으로 나누는 계산의 테스트입니다.
 * @module common/lib/sseParser.test
 */

import { describe, expect, it } from "vitest";

import { createSseParser, type SseEvent } from "@/common/lib/sseParser";

/**
 * 조각들을 차례로 넣고 모인 사건을 돌려줍니다.
 * @param {string[]} chunks - 스트림의 조각
 * @returns {SseEvent[]} 읽은 사건
 */
function read(chunks: string[]): SseEvent[] {
  const events: SseEvent[] = [];
  const feed = createSseParser((event) => events.push(event));
  for (const chunk of chunks) {
    feed(chunk);
  }
  return events;
}

describe("createSseParser", () => {
  it("이름과 내용이 있는 사건을 읽는다", () => {
    expect(read(['event: voice\ndata: {"state":"idle"}\n\n'])).toEqual([
      { name: "voice", data: '{"state":"idle"}' },
    ]);
  });

  it("이름이 없으면 message로 읽는다", () => {
    expect(read(["data: hello\n\n"])).toEqual([{ name: "message", data: "hello" }]);
  });

  it("조각이 어디서 끊겨도 같은 사건을 읽는다", () => {
    const text = 'event: level\r\ndata: {"mic":0.5}\r\n\r\nevent: turn\ndata: 1\n\n';
    const whole = read([text]);
    for (let cut = 1; cut < text.length; cut += 1) {
      expect(read([text.slice(0, cut), text.slice(cut)])).toEqual(whole);
    }
    expect(whole).toEqual([
      { name: "level", data: '{"mic":0.5}' },
      { name: "turn", data: "1" },
    ]);
  });

  it("여러 줄의 내용은 줄바꿈으로 잇는다", () => {
    expect(read(["data: one\ndata: two\n\n"])).toEqual([{ name: "message", data: "one\ntwo" }]);
  });

  it("주석과 모르는 항목은 건너뛰고, 내용이 없는 사건은 알리지 않는다", () => {
    expect(read([": keep-alive\n\n", "event: voice\n\n", "id: 3\nretry: 10\ndata: x\n\n"])).toEqual(
      [{ name: "message", data: "x" }],
    );
  });

  it("앞 사건의 이름이 다음 사건에 남지 않는다", () => {
    expect(read(["event: voice\ndata: a\n\ndata: b\n\n"])).toEqual([
      { name: "voice", data: "a" },
      { name: "message", data: "b" },
    ]);
  });

  it("끝나지 않은 사건은 알리지 않는다", () => {
    expect(read(["event: voice\ndata: a\n"])).toEqual([]);
  });
});
