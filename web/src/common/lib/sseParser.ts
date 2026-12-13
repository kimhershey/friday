/**
 * @file sseParser.ts
 * @description 사건 스트림(text/event-stream)의 글을 사건으로 나눕니다.
 * @module common/lib/sseParser
 *
 * 글은 조각나서 오므로, 조각을 차례로 넣으면 온전한 사건이 모일 때마다 알립니다. 사건의 이름을 가리지 않고
 * 모두 알리므로, 창 하나가 받은 스트림을 다른 창과 나눠 쓸 수 있습니다(common/services/sharedEventStream).
 */

/** 이름을 적지 않은 사건의 이름. 브라우저의 EventSource와 같습니다. */
export const DEFAULT_SSE_EVENT = "message";

/** 스트림에서 읽은 사건 하나. */
export type SseEvent = {
  /** 사건의 이름 */
  name: string;
  /** 사건의 내용. 여러 줄이면 줄바꿈으로 잇습니다. */
  data: string;
};

/**
 * 사건 스트림의 조각을 받아 사건으로 나누는 함수를 만듭니다.
 * @param {(event: SseEvent) => void} onEvent - 사건 하나가 모였을 때
 * @returns {(chunk: string) => void} 조각을 넣는 함수
 */
export function createSseParser(onEvent: (event: SseEvent) => void): (chunk: string) => void {
  let buffer = "";
  let name = "";
  let dataLines: string[] = [];
  // 조각이 "\r"로 끝났으면, 다음 조각의 첫 "\n"은 같은 줄바꿈입니다.
  let endedWithReturn = false;

  /** 줄 하나를 읽어 사건에 더하거나, 빈 줄이면 모인 사건을 알립니다. */
  const takeLine = (line: string): void => {
    // 1) 빈 줄: 사건의 끝. 내용이 없는 사건은 알리지 않습니다.
    if (line === "") {
      if (dataLines.length > 0) {
        onEvent({ name: name === "" ? DEFAULT_SSE_EVENT : name, data: dataLines.join("\n") });
      }
      name = "";
      dataLines = [];
      return;
    }
    // 2) 쌍점으로 시작하는 줄은 주석(연결을 살려 두는 신호)입니다.
    if (line.startsWith(":")) {
      return;
    }
    // 3) "이름: 값". 쌍점 뒤의 빈칸 하나는 뺍니다.
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }
    if (field === "event") {
      name = value;
      return;
    }
    if (field === "data") {
      dataLines.push(value);
    }
  };

  return (chunk: string): void => {
    let text = chunk;
    if (endedWithReturn && text.startsWith("\n")) {
      text = text.slice(1);
    }
    if (text === "") {
      return;
    }
    endedWithReturn = text.endsWith("\r");
    buffer += text;

    // 줄바꿈(\r\n, \n, \r)마다 잘라 읽고, 끝나지 않은 줄은 다음 조각을 기다립니다.
    const lines = buffer.split(/\r\n|\n|\r/);
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      takeLine(line);
    }
  };
}
