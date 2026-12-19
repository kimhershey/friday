/**
 * @file screenAccess.ts
 * @description 요청이 프라이데이가 띄운 화면에서 온 것인지 화면 토큰으로 판단합니다(NF-08, IF-01, IF-14).
 * @module common/server/screenAccess
 *
 * 로그인이 없으므로, 호스트 에이전트가 띄운 창만 화면과 API를 쓰게 합니다. 작업 실행기가 뜰 때마다 토큰을
 * 두 개 만들어 웹 서버와 호스트 에이전트에 줍니다. 호스트 에이전트는 창을 열 때 토큰을 한 번 내고
 * (`/api/screen-session`), 웹 서버는 그 창에 쿠키를 심어 그 뒤의 요청을 알아봅니다.
 * - 프라이데이 화면의 토큰: 화면과 모든 API를 씁니다.
 * - 상태 표시 화면의 토큰: 막과 마크의 화면과 상태 스트림만 읽습니다. 대화, 승인, 설정 API는 쓰지 못합니다.
 * 토큰을 정하지 않았으면(개발할 때) 확인하지 않습니다. 여기는 계산만 하고 환경변수와 요청은 읽지 않습니다.
 */

import {
  PANEL_ID_PARAM,
  PANEL_VIEW,
  SCREEN_VIEW_PARAM,
  SIDE_MARK_VIEW,
  SIDE_VIEW,
  VEIL_VIEW,
  WINDOW_VIEW,
  readPanelId,
} from "@/common/lib/screenView";

/** 화면의 종류. main은 프라이데이 화면(EU-13), overlay는 상태 표시 화면(EU-15)입니다. */
export type ScreenKind = "main" | "overlay";

export const SCREEN_KINDS: readonly ScreenKind[] = ["main", "overlay"];

/** 화면마다 심는 쿠키의 이름. 두 화면이 같은 쿠키 보관함을 쓰므로 이름을 나눕니다. */
export const SCREEN_COOKIES: Readonly<Record<ScreenKind, string>> = {
  main: "friday_screen",
  overlay: "friday_overlay",
};

/** 화면마다 토큰을 내고 난 뒤에 여는 주소 */
export const SCREEN_PATHS: Readonly<Record<ScreenKind, string>> = {
  main: "/",
  overlay: "/overlay",
};

/** 화면마다 창이 고를 수 있는 보기. 그 밖의 값은 화면의 주소에 싣지 않습니다. */
export const SCREEN_VIEWS: Readonly<Record<ScreenKind, readonly string[]>> = {
  main: [WINDOW_VIEW, SIDE_VIEW, SIDE_MARK_VIEW, PANEL_VIEW],
  overlay: [VEIL_VIEW],
};

/** 토큰을 내고 쿠키를 받는 주소 */
export const SCREEN_SESSION_PATH = "/api/screen-session";

/** 이보다 짧은 토큰은 받지 않습니다. 작업 실행기가 만드는 토큰은 43자입니다. */
export const MIN_SCREEN_TOKEN_LENGTH = 32;

/** 화면마다의 토큰. 값은 로그와 응답에 넣지 않습니다. */
export type ScreenTokens = Readonly<Record<ScreenKind, string>>;

export type ScreenRequest = {
  /** HTTP 방식 */
  method: string;
  /** 주소의 경로 */
  pathname: string;
  /** 요청의 Cookie 머리말. 없으면 null */
  cookieHeader: string | null;
};

/** 토큰 없이 열어 두는 경로의 앞머리: 화면이 쓰는 정적 파일 */
const OPEN_PREFIXES: readonly string[] = ["/_next/static/"];
/** 토큰 없이 열어 두는 경로: 작업 실행기의 상태 점검, 토큰을 내는 주소, 브라우저가 알아서 찾는 아이콘 */
const OPEN_PATHS: ReadonlySet<string> = new Set([
  "/api/health/live",
  SCREEN_SESSION_PATH,
  "/favicon.ico",
]);
/** 상태 표시 화면의 토큰으로 읽을 수 있는 경로 */
const OVERLAY_PATHS: ReadonlySet<string> = new Set([
  SCREEN_PATHS.overlay,
  "/api/voice-status",
  "/api/voice-status/stream",
]);
const READ_METHODS: ReadonlySet<string> = new Set(["GET", "HEAD"]);

/**
 * 두 글이 같은지, 어디서 달라지는지에 따라 걸리는 시간이 달라지지 않게 견줍니다.
 * @param {string | undefined} given - 요청이 낸 값
 * @param {string} expected - 맞는 값
 * @returns {boolean} 같으면 true. 맞는 값이 너무 짧으면 늘 false
 */
export function matchesToken(given: string | undefined, expected: string): boolean {
  if (given === undefined || expected.length < MIN_SCREEN_TOKEN_LENGTH) {
    return false;
  }
  if (given.length !== expected.length) {
    return false;
  }
  let difference = 0;
  for (let index = 0; index < expected.length; index += 1) {
    difference |= given.charCodeAt(index) ^ expected.charCodeAt(index);
  }
  return difference === 0;
}

/**
 * Cookie 머리말에서 쿠키 하나의 값을 읽습니다.
 * @param {string | null} cookieHeader - 요청의 Cookie 머리말
 * @param {string} name - 쿠키의 이름
 * @returns {string | undefined} 값. 없으면 undefined
 */
export function readCookie(cookieHeader: string | null, name: string): string | undefined {
  if (cookieHeader === null) {
    return undefined;
  }
  for (const part of cookieHeader.split(";")) {
    const separator = part.indexOf("=");
    if (separator < 0) {
      continue;
    }
    if (part.slice(0, separator).trim() === name) {
      return part.slice(separator + 1).trim();
    }
  }
  return undefined;
}

/**
 * 토큰 없이 열어 두는 경로인지 확인합니다.
 * @param {string} pathname - 주소의 경로
 * @returns {boolean} 열어 두는 경로이면 true
 */
export function isOpenPath(pathname: string): boolean {
  if (OPEN_PATHS.has(pathname)) {
    return true;
  }
  return OPEN_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}

/**
 * 상태 표시 화면의 토큰으로 해도 되는 요청인지 확인합니다. 읽기만 됩니다.
 * @param {string} method - HTTP 방식
 * @param {string} pathname - 주소의 경로
 * @returns {boolean} 해도 되면 true
 */
export function isOverlayRequest(method: string, pathname: string): boolean {
  return READ_METHODS.has(method.toUpperCase()) && OVERLAY_PATHS.has(pathname);
}

/**
 * 요청을 받아도 되는지 화면 토큰으로 판단합니다.
 * @param {ScreenRequest} request - 요청의 방식, 경로, 쿠키
 * @param {ScreenTokens | null} tokens - 화면마다의 토큰. null이면 확인하지 않습니다.
 * @returns {boolean} 받아도 되면 true
 */
export function isScreenRequestAllowed(
  request: ScreenRequest,
  tokens: ScreenTokens | null,
): boolean {
  // 1) 토큰을 정하지 않았거나 열어 두는 경로면 받습니다.
  if (tokens === null || isOpenPath(request.pathname)) {
    return true;
  }

  // 2) 프라이데이 화면의 쿠키가 있으면 모두 받습니다.
  const mainCookie = readCookie(request.cookieHeader, SCREEN_COOKIES.main);
  if (matchesToken(mainCookie, tokens.main)) {
    return true;
  }

  // 3) 상태 표시 화면의 쿠키로는 막과 마크의 화면과 상태 스트림만 읽습니다.
  const overlayCookie = readCookie(request.cookieHeader, SCREEN_COOKIES.overlay);
  if (!matchesToken(overlayCookie, tokens.overlay)) {
    return false;
  }
  return isOverlayRequest(request.method, request.pathname);
}

/**
 * 글이 화면의 종류인지 확인합니다.
 * @param {string | null} value - 확인할 글
 * @returns {boolean} 화면의 종류이면 true
 */
export function isScreenKind(value: string | null): value is ScreenKind {
  return value !== null && (SCREEN_KINDS as readonly string[]).includes(value);
}

/**
 * 토큰을 내고 난 뒤에 여는 화면의 경로를 만듭니다. 창이 고른 보기는 그 화면에 있는 것만 싣습니다.
 * @param {ScreenKind} screen - 화면의 종류
 * @param {string | null} view - 창이 고른 보기. 없으면 null
 * @param {string | null} [panelId] - 판 하나만 그리는 보기일 때의 판 이름. 아는 이름만 싣습니다.
 * @returns {string} 화면의 경로. 보기가 맞으면 뒤에 붙습니다.
 */
export function screenPathOf(
  screen: ScreenKind,
  view: string | null,
  panelId: string | null = null,
): string {
  if (view === null || !SCREEN_VIEWS[screen].includes(view)) {
    return SCREEN_PATHS[screen];
  }
  const path = `${SCREEN_PATHS[screen]}?${SCREEN_VIEW_PARAM}=${view}`;
  if (view !== PANEL_VIEW) {
    return path;
  }
  // 판 하나만 그리는 보기는 어느 판인지 알아야 합니다. 모르는 이름이면 보기를 싣지 않습니다.
  const knownPanel = readPanelId(panelId);
  if (knownPanel === null) {
    return SCREEN_PATHS[screen];
  }
  return `${path}&${PANEL_ID_PARAM}=${knownPanel}`;
}
