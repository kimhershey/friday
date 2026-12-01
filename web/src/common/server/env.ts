/**
 * @file env.ts
 * @description 웹 서버가 환경변수를 읽는 한 곳입니다. 저장소 루트의 .env도 함께 읽습니다.
 * @module common/server/env
 *
 * 값을 찾는 순서는 파이썬 실행 단위와 같습니다. 실제 환경변수가 먼저이고, 없으면 루트의 .env입니다.
 * 주소, 포트, 토큰을 코드에 적지 않기 위해 서버 코드는 이 모듈로만 환경변수를 읽습니다.
 */

import "server-only";

import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { parseEnv } from "node:util";

/** 웹 서버는 web/ 에서 뜨므로 .env는 한 단계 위에 있습니다. */
const ROOT_ENV_FILE = path.resolve(process.cwd(), "..", ".env");

type EnvValues = Readonly<Record<string, string | undefined>>;

let cachedFileValues: EnvValues | null = null;

/**
 * 루트의 .env를 한 번만 읽어 기억합니다. 파일이 없으면 빈 값입니다.
 * @returns {EnvValues} .env에 적힌 값
 */
function loadFileValues(): EnvValues {
  if (cachedFileValues !== null) {
    return cachedFileValues;
  }
  if (!existsSync(ROOT_ENV_FILE)) {
    cachedFileValues = {};
    return cachedFileValues;
  }
  cachedFileValues = parseEnv(readFileSync(ROOT_ENV_FILE, "utf8"));
  return cachedFileValues;
}

/**
 * 환경변수 하나를 읽습니다.
 * @param {string} name - 환경변수 이름
 * @returns {string | undefined} 값. 어디에도 없거나 비어 있으면 undefined
 */
export function readEnv(name: string): string | undefined {
  // 1) 실제 환경변수가 있으면 그것을 씁니다.
  const processValue = process.env[name];
  if (processValue !== undefined && processValue !== "") {
    return processValue;
  }

  // 2) 없으면 루트의 .env에서 찾습니다.
  const fileValue = loadFileValues()[name];
  if (fileValue === undefined || fileValue === "") {
    return undefined;
  }
  return fileValue;
}
