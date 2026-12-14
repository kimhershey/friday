/**
 * @file sharedEventStream.test.ts
 * @description 사건 스트림을 여러 창이 연결 하나로 나눠 받는 것을, 가짜 창과 가짜 스트림으로 확인합니다.
 * @module common/services/sharedEventStream.test
 */

import { describe, expect, it } from "vitest";

import type { BroadcastLink } from "@/common/lib/broadcastLink";
import {
  openSharedEventStream,
  type SharedStreamEnvironment,
  type StreamHandlers,
} from "@/common/services/sharedEventStream";

const OPTIONS = { path: "/api/stream", transientEvents: ["level"], reconnectDelayMs: 3000 };

/** 가짜 길: 받는 함수를 들고 있습니다. */
type FakeLink = BroadcastLink & { receive: ((data: unknown) => void) | null };

/** 가짜 브라우저: 창끼리의 길, 잠금, 서버의 스트림을 흉내 냅니다. */
class FakeBrowser {
  private channels: FakeLink[] = [];
  private lockQueue: { hold: () => Promise<void>; signal: AbortSignal }[] = [];
  private isLocked = false;
  private nextId = 0;
  /** 지금 열려 있는 스트림의 받는 쪽 */
  sources: StreamHandlers[] = [];
  hasChannel = true;
  hasLocks = true;

  /** 창 하나의 환경을 만듭니다. */
  windowEnvironment(): SharedStreamEnvironment {
    return {
      createChannel: () => (this.hasChannel ? this.openChannel() : null),
      requestLock: (_name, signal, hold) => {
        if (!this.hasLocks) {
          return null;
        }
        this.lockQueue.push({ hold, signal });
        this.grantLock();
        return new Promise(() => undefined);
      },
      openSource: (_path, _delay, handlers) => {
        this.sources.push(handlers);
        return () => {
          this.sources = this.sources.filter((source) => source !== handlers);
        };
      },
      createId: () => {
        this.nextId += 1;
        return `window-${this.nextId}`;
      },
    };
  }

  /** 서버가 사건을 보냅니다. */
  emit(name: string, data: string): void {
    for (const source of [...this.sources]) {
      source.onEvent(name, data);
    }
  }

  /** 서버의 스트림이 끊깁니다. */
  drop(): void {
    for (const source of [...this.sources]) {
      source.onDown();
    }
  }

  private openChannel(): FakeLink {
    const channel: FakeLink = {
      receive: null,
      listen: (listener) => {
        channel.receive = listener;
      },
      postMessage: (message) => {
        // 보낸 길 말고 다른 길에만 닿습니다(BroadcastChannel과 같음).
        for (const other of [...this.channels]) {
          if (other !== channel) {
            other.receive?.(structuredClone(message));
          }
        }
      },
      close: () => {
        this.channels = this.channels.filter((other) => other !== channel);
      },
    };
    this.channels.push(channel);
    return channel;
  }

  private grantLock(): void {
    if (this.isLocked) {
      return;
    }
    const next = this.lockQueue.shift();
    if (next === undefined) {
      return;
    }
    if (next.signal.aborted) {
      this.grantLock();
      return;
    }
    this.isLocked = true;
    void next.hold().then(() => {
      this.isLocked = false;
      this.grantLock();
    });
  }
}

/** 창 하나가 받은 것을 적어 두는 곳. */
type Seen = { log: string[]; close: () => void };

/**
 * 창 하나를 띄워 스트림을 받게 합니다.
 * @param {FakeBrowser} browser - 가짜 브라우저
 * @returns {Seen} 받은 것과 닫는 함수
 */
function openWindow(browser: FakeBrowser): Seen {
  const log: string[] = [];
  const close = openSharedEventStream(
    OPTIONS,
    { onEvent: (name, data) => log.push(`${name}=${data}`), onDown: () => log.push("down") },
    browser.windowEnvironment(),
  );
  return { log, close };
}

/** 잠금을 넘겨받는 약속이 풀릴 때까지 기다립니다. */
async function settle(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
}

describe("openSharedEventStream", () => {
  it("창이 여럿이어도 스트림은 하나만 열고, 모든 창이 같은 사건을 받는다", () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    const second = openWindow(browser);
    const third = openWindow(browser);

    browser.emit("voice", "idle");

    expect(browser.sources).toHaveLength(1);
    expect(first.log).toEqual(["voice=idle"]);
    expect(second.log).toEqual(["voice=idle"]);
    expect(third.log).toEqual(["voice=idle"]);
  });

  it("뒤늦게 뜬 창은 사건 이름마다의 마지막 값을 받고, 지나가는 사건은 받지 않는다", () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    browser.emit("voice", "idle");
    browser.emit("voice", "listening");
    browser.emit("display", "maximized");
    browser.emit("level", "0.4");

    const late = openWindow(browser);

    expect(late.log).toEqual(["voice=listening", "display=maximized"]);
    // 먼저 뜬 창은 다시 받지 않습니다.
    expect(first.log).toEqual(["voice=idle", "voice=listening", "display=maximized", "level=0.4"]);
  });

  it("스트림이 끊기면 모든 창에 알리고, 끊긴 동안 뜬 창도 끊긴 것을 안다", () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    const second = openWindow(browser);
    browser.emit("voice", "idle");

    browser.drop();
    const late = openWindow(browser);

    expect(first.log).toEqual(["voice=idle", "down"]);
    expect(second.log).toEqual(["voice=idle", "down"]);
    // 끊기기 전의 값은 전하지 않습니다.
    expect(late.log).toEqual(["down"]);

    browser.emit("voice", "idle");
    expect(late.log).toEqual(["down", "voice=idle"]);
  });

  it("맡은 창이 닫히면 남은 창이 이어받아 스트림을 다시 연다", async () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    const second = openWindow(browser);
    const third = openWindow(browser);
    browser.emit("voice", "idle");

    first.close();
    await settle();
    browser.emit("voice", "speaking");

    expect(browser.sources).toHaveLength(1);
    // 그사이의 사건을 놓쳤을 수 있으므로 끊겼다가 이어진 것으로 알립니다.
    expect(second.log).toEqual(["voice=idle", "down", "voice=speaking"]);
    expect(third.log).toEqual(["voice=idle", "down", "voice=speaking"]);
    expect(first.log).toEqual(["voice=idle"]);
  });

  it("맡지 않은 창이 닫혀도 스트림은 그대로다", async () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    const second = openWindow(browser);

    second.close();
    await settle();
    browser.emit("voice", "idle");

    expect(browser.sources).toHaveLength(1);
    expect(first.log).toEqual(["voice=idle"]);
    expect(second.log).toEqual([]);
  });

  it("모든 창이 닫히면 스트림도 닫힌다", async () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    const second = openWindow(browser);

    first.close();
    await settle();
    second.close();
    await settle();

    expect(browser.sources).toHaveLength(0);
  });

  it("창끼리 이야기할 길이나 잠금이 없으면 창마다 스트림을 연다", () => {
    const withoutChannel = new FakeBrowser();
    withoutChannel.hasChannel = false;
    openWindow(withoutChannel);
    openWindow(withoutChannel);
    expect(withoutChannel.sources).toHaveLength(2);

    const withoutLocks = new FakeBrowser();
    withoutLocks.hasLocks = false;
    const alone = openWindow(withoutLocks);
    openWindow(withoutLocks);
    withoutLocks.emit("voice", "idle");
    expect(withoutLocks.sources).toHaveLength(2);
    expect(alone.log).toEqual(["voice=idle"]);
  });

  it("모양이 다른 글은 흘려보낸다", () => {
    const browser = new FakeBrowser();
    const first = openWindow(browser);
    const second = openWindow(browser);
    const stray = browser.windowEnvironment().createChannel("any");

    stray?.postMessage({ type: "event", name: 3, data: "x" });
    stray?.postMessage({ type: "replay", to: "window-2", events: [["voice"]] });
    stray?.postMessage("down");

    expect(first.log).toEqual([]);
    expect(second.log).toEqual([]);
  });
});
