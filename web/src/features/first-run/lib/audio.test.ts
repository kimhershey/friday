/**
 * @file audio.test.ts
 * @description 소리 장치의 상태 읽기, 장치 고르기 거르기, 마이크의 상태 고르기, 호출어 횟수 세기를 확인합니다.
 * @module features/first-run/lib/audio.test
 */

import { describe, expect, it } from "vitest";

import {
  parseAudioDevices,
  parseTestTone,
  sanitizeAudioSelection,
} from "@/features/first-run/lib/audioParse";
import {
  HEARD_LEVEL,
  deviceLabel,
  deviceOptions,
  microphoneState,
  microphoneTone,
  nextWakeCount,
} from "@/features/first-run/lib/audioView";
import type { AudioDevices } from "@/features/first-run/types/audio";

const READY_JSON = {
  availability: "ready",
  inputs: ["마이크 (USB), MME", "헤드셋, MME"],
  outputs: ["스피커 (Realtek), MME"],
  input: "",
  output: "스피커 (Realtek), MME",
  microphone_open: true,
  microphone_level: 40,
};

const READY: AudioDevices = {
  availability: "ready",
  inputs: ["마이크 (USB), MME", "헤드셋, MME"],
  outputs: ["스피커 (Realtek), MME"],
  input: "",
  output: "스피커 (Realtek), MME",
  microphoneOpen: true,
  microphoneLevel: 40,
};

describe("parseAudioDevices", () => {
  it("백엔드의 상태를 읽습니다", () => {
    expect(parseAudioDevices(READY_JSON)).toEqual(READY);
  });

  it("모양이 다르면 받지 않습니다", () => {
    expect(
      parseAudioDevices({ ...READY_JSON, availability: "sleeping" }),
    ).toBeNull();
    expect(parseAudioDevices({ ...READY_JSON, inputs: [1, 2] })).toBeNull();
    expect(
      parseAudioDevices({ ...READY_JSON, microphone_level: "loud" }),
    ).toBeNull();
    expect(parseAudioDevices(null)).toBeNull();
  });
});

describe("parseTestTone", () => {
  it("낸 소리의 길이를 읽습니다", () => {
    expect(parseTestTone({ seconds: 0.62 })).toBe(0.62);
    expect(parseTestTone({ seconds: "0.62" })).toBeNull();
  });
});

describe("sanitizeAudioSelection", () => {
  it("아는 항목만 남깁니다", () => {
    expect(
      sanitizeAudioSelection({ input: "헤드셋, MME", extra: true }),
    ).toEqual({
      input: "헤드셋, MME",
    });
    // 빈 글은 기본 장치로 돌아가라는 뜻이라 그대로 넘깁니다.
    expect(sanitizeAudioSelection({ output: "" })).toEqual({ output: "" });
  });

  it("바꿀 것이 없거나 글이 아니면 받지 않습니다", () => {
    expect(sanitizeAudioSelection({})).toBeNull();
    expect(sanitizeAudioSelection({ input: 3 })).toBeNull();
    expect(sanitizeAudioSelection({ output: "가".repeat(201) })).toBeNull();
  });
});

describe("microphoneState", () => {
  it("아직 읽지 못했으면 확인하는 중입니다", () => {
    expect(microphoneState(null, false)).toBe("checking");
  });

  it("소리 장치를 볼 수 없으면 그 까닭을 그대로 알립니다", () => {
    expect(
      microphoneState({ ...READY, availability: "host_offline" }, true),
    ).toBe("host_offline");
    expect(microphoneState({ ...READY, availability: "no_audio" }, false)).toBe(
      "no_audio",
    );
  });

  it("마이크가 닫혀 있으면 들린 적이 있어도 닫혀 있다고 알립니다", () => {
    expect(microphoneState({ ...READY, microphoneOpen: false }, true)).toBe(
      "closed",
    );
  });

  it("충분히 큰 소리가 들어오면 잘 들린다고 알립니다", () => {
    expect(
      microphoneState({ ...READY, microphoneLevel: HEARD_LEVEL }, false),
    ).toBe("heard");
    expect(
      microphoneState({ ...READY, microphoneLevel: HEARD_LEVEL - 1 }, false),
    ).toBe("quiet");
  });

  it("한 번 들렸으면 조용해져도 잘 들린다고 둡니다", () => {
    expect(microphoneState(READY, true)).toBe("heard");
  });

  it("상태마다 색을 고릅니다", () => {
    expect(microphoneTone("heard")).toBe("ok");
    expect(microphoneTone("quiet")).toBe("muted");
    expect(microphoneTone("closed")).toBe("warn");
  });
});

describe("deviceLabel", () => {
  it("끝에 붙은 소리 방식을 뗍니다", () => {
    expect(deviceLabel("마이크 (USB), MME")).toBe("마이크 (USB)");
    // 이름 안의 쉼표는 그대로 둡니다. 맨 끝의 것만 소리 방식입니다.
    expect(deviceLabel("Speakers, Left, Windows WASAPI")).toBe(
      "Speakers, Left",
    );
  });

  it("소리 방식이 붙지 않은 이름은 그대로 둡니다", () => {
    expect(deviceLabel("USB")).toBe("USB");
  });
});

describe("deviceOptions", () => {
  it("지금 쓰는 장치가 목록에 없으면 앞에 넣습니다", () => {
    expect(deviceOptions(["A, MME", "B, MME"], "USB")).toEqual([
      "USB",
      "A, MME",
      "B, MME",
    ]);
  });

  it("기본 장치이거나 목록에 있으면 그대로 둡니다", () => {
    expect(deviceOptions(["A, MME"], "")).toEqual(["A, MME"]);
    expect(deviceOptions(["A, MME"], "A, MME")).toEqual(["A, MME"]);
  });
});

describe("nextWakeCount", () => {
  it("기다리다가 듣기로 바뀌면 한 번 셉니다", () => {
    expect(nextWakeCount(0, "idle", "listening")).toBe(1);
  });

  it("듣는 중에 이름만 다시 부르면 생각 중에서 듣기로 돌아와도 셉니다", () => {
    expect(nextWakeCount(1, "thinking", "listening")).toBe(2);
  });

  it("세 번 연달아 부르면 세 번을 셉니다", () => {
    // 첫 호출은 기다림에서, 이어 부른 두 번은 이름만 부른 말을 확인한 뒤 듣기로 돌아옵니다.
    const states = [
      "idle",
      "listening",
      "thinking",
      "listening",
      "thinking",
      "idle",
      "listening",
    ] as const;
    let count = 0;
    for (let index = 1; index < states.length; index += 1) {
      count = nextWakeCount(count, states[index - 1], states[index]);
    }
    expect(count).toBe(3);
  });

  it("그 밖의 바뀜은 세지 않습니다", () => {
    // 답을 말한 뒤의 후속 대기는 호출어를 알아들은 것이 아닙니다.
    expect(nextWakeCount(1, "speaking", "listening")).toBe(1);
    expect(nextWakeCount(1, "listening", "idle")).toBe(1);
    expect(nextWakeCount(1, null, "listening")).toBe(1);
    expect(nextWakeCount(1, "listening", "thinking")).toBe(1);
  });

  it("세 번을 넘겨 세지 않습니다", () => {
    expect(nextWakeCount(3, "idle", "listening")).toBe(3);
  });
});
