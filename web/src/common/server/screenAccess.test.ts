/**
 * @file screenAccess.test.ts
 * @description 프라이데이가 띄운 화면에서 온 요청만 받는지 확인합니다(NF-08).
 * @module common/server/screenAccess.test
 */

import { describe, expect, it } from "vitest";

import {
  isOpenPath,
  isOverlayRequest,
  isScreenKind,
  isScreenRequestAllowed,
  matchesToken,
  readCookie,
  screenPathOf,
  type ScreenRequest,
  type ScreenTokens,
} from "@/common/server/screenAccess";

const MAIN = "m".repeat(43);
const OVERLAY = "o".repeat(43);
const TOKENS: ScreenTokens = { main: MAIN, overlay: OVERLAY };

/**
 * 요청 하나를 만듭니다.
 * @param {string} pathname - 주소의 경로
 * @param {string | null} cookieHeader - Cookie 머리말
 * @param {string} method - HTTP 방식
 * @returns {ScreenRequest} 요청
 */
function requestOf(
  pathname: string,
  cookieHeader: string | null,
  method: string = "GET",
): ScreenRequest {
  return { method, pathname, cookieHeader };
}

describe("matchesToken", () => {
  it("같은 값만 맞습니다", () => {
    expect(matchesToken(MAIN, MAIN)).toBe(true);
    expect(matchesToken(`${MAIN.slice(0, -1)}x`, MAIN)).toBe(false);
    expect(matchesToken(MAIN.slice(0, -1), MAIN)).toBe(false);
    expect(matchesToken(undefined, MAIN)).toBe(false);
  });

  it("맞는 값이 너무 짧거나 비어 있으면 어떤 값도 맞지 않습니다", () => {
    expect(matchesToken("", "")).toBe(false);
    expect(matchesToken("short", "short")).toBe(false);
  });
});

describe("readCookie", () => {
  it("이름으로 값을 찾습니다", () => {
    const header = `theme=dark; friday_screen=${MAIN}; other=1`;

    expect(readCookie(header, "friday_screen")).toBe(MAIN);
    expect(readCookie(header, "other")).toBe("1");
    expect(readCookie(header, "friday_overlay")).toBeUndefined();
    expect(readCookie(null, "friday_screen")).toBeUndefined();
  });

  it("이름의 일부만 같은 쿠키는 고르지 않습니다", () => {
    expect(readCookie(`xfriday_screen=${MAIN}`, "friday_screen")).toBeUndefined();
    expect(readCookie("broken; friday_screen", "friday_screen")).toBeUndefined();
  });
});

describe("isOpenPath", () => {
  it("정적 파일, 상태 점검, 토큰을 내는 주소는 열어 둡니다", () => {
    expect(isOpenPath("/_next/static/chunks/main.js")).toBe(true);
    expect(isOpenPath("/api/health/live")).toBe(true);
    expect(isOpenPath("/api/screen-session")).toBe(true);
    expect(isOpenPath("/favicon.ico")).toBe(true);
  });

  it("화면과 API는 열어 두지 않습니다", () => {
    expect(isOpenPath("/")).toBe(false);
    expect(isOpenPath("/overlay")).toBe(false);
    expect(isOpenPath("/api/messages")).toBe(false);
    expect(isOpenPath("/api/health/live/extra")).toBe(false);
    expect(isOpenPath("/_next/image")).toBe(false);
  });
});

describe("isOverlayRequest", () => {
  it("막과 마크의 화면과 상태 스트림만 읽습니다", () => {
    expect(isOverlayRequest("GET", "/overlay")).toBe(true);
    expect(isOverlayRequest("GET", "/api/voice-status")).toBe(true);
    expect(isOverlayRequest("get", "/api/voice-status/stream")).toBe(true);
    expect(isOverlayRequest("POST", "/api/voice-status")).toBe(false);
    expect(isOverlayRequest("GET", "/")).toBe(false);
    expect(isOverlayRequest("GET", "/api/approvals")).toBe(false);
    expect(isOverlayRequest("PUT", "/api/display/mode")).toBe(false);
  });
});

describe("isScreenRequestAllowed", () => {
  it("화면 토큰을 정하지 않았으면 확인하지 않습니다", () => {
    expect(isScreenRequestAllowed(requestOf("/api/messages", null, "POST"), null)).toBe(true);
  });

  it("쿠키가 없으면 화면과 API를 받지 않고, 열어 두는 경로만 받습니다", () => {
    expect(isScreenRequestAllowed(requestOf("/", null), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/overlay", null), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/api/messages", null, "POST"), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/api/health/live", null), TOKENS)).toBe(true);
    expect(isScreenRequestAllowed(requestOf("/_next/static/app.css", null), TOKENS)).toBe(true);
  });

  it("프라이데이 화면의 쿠키로는 모두 받습니다", () => {
    const cookie = `friday_screen=${MAIN}`;

    expect(isScreenRequestAllowed(requestOf("/", cookie), TOKENS)).toBe(true);
    expect(isScreenRequestAllowed(requestOf("/api/messages", cookie, "POST"), TOKENS)).toBe(true);
    expect(isScreenRequestAllowed(requestOf("/overlay", cookie), TOKENS)).toBe(true);
  });

  it("상태 표시 화면의 쿠키로는 대화, 승인, 설정을 쓰지 못합니다", () => {
    const cookie = `friday_overlay=${OVERLAY}`;

    expect(isScreenRequestAllowed(requestOf("/overlay", cookie), TOKENS)).toBe(true);
    expect(isScreenRequestAllowed(requestOf("/api/voice-status/stream", cookie), TOKENS)).toBe(
      true,
    );
    expect(isScreenRequestAllowed(requestOf("/", cookie), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/api/messages", cookie, "POST"), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/api/approvals", cookie), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/api/settings/hotkeys", cookie, "PUT"), TOKENS)).toBe(
      false,
    );
  });

  it("다른 화면의 토큰을 쿠키에 넣어도 받지 않습니다", () => {
    expect(isScreenRequestAllowed(requestOf("/", `friday_screen=${OVERLAY}`), TOKENS)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/overlay", `friday_overlay=${MAIN}`), TOKENS)).toBe(
      false,
    );
    expect(isScreenRequestAllowed(requestOf("/", `friday_screen=${"x".repeat(43)}`), TOKENS)).toBe(
      false,
    );
  });

  it("토큰을 하나만 정했으면 정하지 않은 화면은 열리지 않습니다", () => {
    const onlyMain: ScreenTokens = { main: MAIN, overlay: "" };

    expect(isScreenRequestAllowed(requestOf("/overlay", "friday_overlay="), onlyMain)).toBe(false);
    expect(isScreenRequestAllowed(requestOf("/", `friday_screen=${MAIN}`), onlyMain)).toBe(true);
  });
});

describe("isScreenKind", () => {
  it("아는 화면만 받습니다", () => {
    expect(isScreenKind("main")).toBe(true);
    expect(isScreenKind("overlay")).toBe(true);
    expect(isScreenKind("admin")).toBe(false);
    expect(isScreenKind(null)).toBe(false);
  });
});

describe("screenPathOf", () => {
  it("그 화면에 있는 보기만 주소에 싣습니다", () => {
    expect(screenPathOf("main", "window")).toBe("/?view=window");
    expect(screenPathOf("main", "side")).toBe("/?view=side");
    expect(screenPathOf("main", "side_mark")).toBe("/?view=side_mark");
    expect(screenPathOf("overlay", "veil")).toBe("/overlay?view=veil");
  });

  it("없는 보기나 다른 화면의 보기는 버립니다", () => {
    expect(screenPathOf("main", null)).toBe("/");
    expect(screenPathOf("main", "veil")).toBe("/");
    expect(screenPathOf("overlay", "window")).toBe("/overlay");
    expect(screenPathOf("overlay", "side")).toBe("/overlay");
    expect(screenPathOf("overlay", "//example.com")).toBe("/overlay");
  });

  it("판 하나만 그리는 보기에는 아는 판의 이름을 함께 싣습니다", () => {
    expect(screenPathOf("main", "panel", "chat")).toBe("/?view=panel&id=chat");
    expect(screenPathOf("main", "panel", "float")).toBe("/?view=panel&id=float");
    expect(screenPathOf("main", "panel", "side_jobs")).toBe("/?view=panel&id=side_jobs");
  });

  it("판의 이름이 없거나 모르는 이름이면 그 보기를 버립니다", () => {
    expect(screenPathOf("main", "panel")).toBe("/");
    expect(screenPathOf("main", "panel", "calculator")).toBe("/");
    expect(screenPathOf("main", "panel", "chat&x=1")).toBe("/");
    expect(screenPathOf("overlay", "panel", "chat")).toBe("/overlay");
    // 다른 보기에는 판의 이름을 싣지 않습니다.
    expect(screenPathOf("main", "window", "chat")).toBe("/?view=window");
  });
});
