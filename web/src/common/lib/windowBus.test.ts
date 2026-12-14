/**
 * @file windowBus.test.ts
 * @description 창끼리 소식과 상태를 주고받는 것을 가짜 길로 확인합니다.
 * @module common/lib/windowBus.test
 */

import { describe, expect, it } from "vitest";

import type { BroadcastLink } from "@/common/lib/broadcastLink";
import { createWindowBus, type WindowBus } from "@/common/lib/windowBus";

type FakeLink = BroadcastLink & { receive: ((data: unknown) => void) | null };

/** 가짜 길의 묶음: 한 길에서 보낸 글이 다른 길에 닿습니다. */
class FakeHub {
  private links: FakeLink[] = [];

  /** 창 하나의 길과 그 길을 쓰는 곳을 만듭니다. */
  openBus(): WindowBus {
    return createWindowBus(this.openLink());
  }

  openLink(): FakeLink {
    const link: FakeLink = {
      receive: null,
      listen: (listener) => {
        link.receive = listener;
      },
      postMessage: (message) => {
        for (const other of [...this.links]) {
          if (other !== link) {
            other.receive?.(structuredClone(message));
          }
        }
      },
      close: () => {
        this.links = this.links.filter((other) => other !== link);
      },
    };
    this.links.push(link);
    return link;
  }
}

describe("createWindowBus", () => {
  it("소식은 이 창과 다른 창의 듣는 쪽에 닿는다", () => {
    const hub = new FakeHub();
    const dock = hub.openBus();
    const float = hub.openBus();
    const heardHere: unknown[] = [];
    const heardThere: unknown[] = [];
    dock.on("open", (value) => heardHere.push(value));
    float.on("open", (value) => heardThere.push(value));

    dock.send("open", { window: "menu" });

    expect(heardHere).toEqual([{ window: "menu" }]);
    expect(heardThere).toEqual([{ window: "menu" }]);
  });

  it("다른 주제의 소식은 듣지 않고, 그만 들으면 더 받지 않는다", () => {
    const hub = new FakeHub();
    const dock = hub.openBus();
    const float = hub.openBus();
    const heard: unknown[] = [];
    const stop = float.on("open", (value) => heard.push(value));

    dock.send("chat", "hello");
    dock.send("open", 1);
    stop();
    dock.send("open", 2);

    expect(heard).toEqual([1]);
  });

  it("상태는 뒤늦게 뜬 창이 물으면 주인이 다시 알려 준다", () => {
    const hub = new FakeHub();
    const float = hub.openBus();
    float.setState("openWindow", "settings");

    const dock = hub.openBus();
    const heard: unknown[] = [];
    dock.onState("openWindow", (value) => heard.push(value));

    expect(heard).toEqual(["settings"]);

    float.setState("openWindow", null);
    expect(heard).toEqual(["settings", null]);
  });

  it("이미 들은 상태는 새로 듣는 쪽에 바로 알린다", () => {
    const hub = new FakeHub();
    const float = hub.openBus();
    const dock = hub.openBus();
    dock.onState("openWindow", () => undefined);
    float.setState("openWindow", "menu");
    float.close();

    const heard: unknown[] = [];
    dock.onState("openWindow", (value) => heard.push(value));

    expect(heard).toEqual(["menu"]);
  });

  it("주인이 아닌 창은 물음에 답하지 않는다", () => {
    const hub = new FakeHub();
    const float = hub.openBus();
    const dock = hub.openBus();
    float.setState("openWindow", "menu");
    dock.onState("openWindow", () => undefined);
    float.close();

    const late = hub.openBus();
    const heard: unknown[] = [];
    late.onState("openWindow", (value) => heard.push(value));

    // 값을 들었을 뿐인 창(dock)은 주인이 아니므로 대신 알리지 않습니다.
    expect(heard).toEqual([]);
  });

  it("길이 없으면 이 창 안에서만 주고받는다", () => {
    const bus = createWindowBus(null);
    const heard: unknown[] = [];
    bus.on("open", (value) => heard.push(value));
    bus.onState("mode", (value) => heard.push(value));

    bus.send("open", 1);
    bus.setState("mode", "wide");

    expect(heard).toEqual([1, "wide"]);
  });

  it("모양이 다른 글은 흘려보낸다", () => {
    const hub = new FakeHub();
    const bus = hub.openBus();
    const heard: unknown[] = [];
    bus.on("open", (value) => heard.push(value));
    const stray = hub.openLink();

    stray.postMessage("open");
    stray.postMessage({ topic: 3, kind: "news", value: 1 });
    stray.postMessage({ topic: "open", kind: "shout", value: 1 });

    expect(heard).toEqual([]);
  });
});
