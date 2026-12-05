/**
 * @file loopbackGuard.ts
 * @description 요청이 이 PC 안에서, 프라이데이 화면에서 온 것인지 머리말로 판단합니다(NF-08).
 * @module common/server/loopbackGuard
 *
 * 로그인이 없으므로 웹 서버는 127.0.0.1에만 열고, 다음 두 가지를 막습니다.
 * - 다른 이름으로 이 PC의 포트를 가리키게 하는 공격(DNS rebinding): Host가 이 PC의 이름이어야 합니다.
 * - 다른 사이트의 페이지가 API를 부르는 것: Origin과 Sec-Fetch-Site가 같은 출처여야 합니다.
 * 프라이데이가 띄운 화면인지는 화면 토큰으로 따로 확인합니다(common/server/screenAccess).
 */

const LOOPBACK_HOSTNAMES: ReadonlySet<string> = new Set(["127.0.0.1", "localhost", "::1"]);
const SAME_ORIGIN_FETCH_SITES: ReadonlySet<string> = new Set(["same-origin", "none"]);

export type LocalRequestRejection = "host" | "origin" | "fetch_site";

export type LocalRequestCheck =
  | { isAllowed: true }
  | { isAllowed: false; reason: LocalRequestRejection };

export type LocalRequestOptions = {
  /** true면 같은 출처에서 온 요청만 받습니다. API에 씁니다. */
  requireSameOrigin: boolean;
};

/**
 * 이름이 이 PC 자신을 가리키는지 확인합니다.
 * @param {string} hostname - 포트를 뺀 호스트 이름
 * @returns {boolean} 이 PC를 가리키면 true
 */
export function isLoopbackHostname(hostname: string): boolean {
  const withoutBrackets = hostname.replace(/^\[|\]$/g, "");
  return LOOPBACK_HOSTNAMES.has(withoutBrackets.toLowerCase());
}

/**
 * Host 머리말에서 포트를 뺀 이름을 꺼냅니다.
 * @param {string} host - "127.0.0.1:3000", "[::1]:3000" 같은 Host 머리말
 * @returns {string} 호스트 이름
 */
function extractHostname(host: string): string {
  const isBracketedIpv6 = host.startsWith("[");
  if (isBracketedIpv6) {
    return host.slice(0, host.indexOf("]") + 1);
  }
  return host.split(":")[0] ?? "";
}

/**
 * Origin이 요청을 받은 주소(Host)와 같은 출처인지 확인합니다.
 * @param {string} origin - Origin 머리말
 * @param {string} host - Host 머리말
 * @returns {boolean} 같은 출처이면 true
 */
function isSameOrigin(origin: string, host: string): boolean {
  if (!URL.canParse(origin)) {
    return false;
  }
  return new URL(origin).host.toLowerCase() === host.toLowerCase();
}

/**
 * 요청 머리말을 보고 이 PC 안의 화면에서 온 요청인지 판단합니다.
 * @param {Headers} headers - 요청 머리말
 * @param {LocalRequestOptions} options - 같은 출처까지 확인할지
 * @returns {LocalRequestCheck} 받아도 되는지와, 안 되면 그 이유
 */
export function checkLocalRequest(
  headers: Headers,
  options: LocalRequestOptions,
): LocalRequestCheck {
  // 1) 요청이 향한 이름이 이 PC여야 합니다.
  const host = headers.get("host");
  if (host === null || !isLoopbackHostname(extractHostname(host))) {
    return { isAllowed: false, reason: "host" };
  }
  if (!options.requireSameOrigin) {
    return { isAllowed: true };
  }

  // 2) 브라우저가 출처를 알려 주면 요청을 받은 주소와 같아야 합니다.
  const origin = headers.get("origin");
  if (origin !== null && !isSameOrigin(origin, host)) {
    return { isAllowed: false, reason: "origin" };
  }

  // 3) 브라우저가 요청의 관계를 알려 주면 같은 출처이거나 사용자가 직접 연 것이어야 합니다.
  const fetchSite = headers.get("sec-fetch-site");
  if (fetchSite !== null && !SAME_ORIGIN_FETCH_SITES.has(fetchSite)) {
    return { isAllowed: false, reason: "fetch_site" };
  }

  return { isAllowed: true };
}
