/**
 * @file run-next.mjs
 * @description 환경변수의 주소와 포트로 Next.js를 띄우거나 빌드합니다. `npm run dev`, `start`, `build`가 씁니다.
 * @module scripts/run-next
 *
 * 주소와 포트를 package.json에 적지 않기 위한 얇은 실행기입니다. 값은 실제 환경변수가 먼저이고,
 * 없으면 저장소 루트의 .env, 그것도 없으면 공용 설정(shared/config)과 같은 기본값을 씁니다.
 */

import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseEnv } from "node:util";

const WEB_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const ROOT_ENV_FILE = path.resolve(WEB_DIR, "..", ".env");
const NEXT_BIN = path.join(WEB_DIR, "node_modules", "next", "dist", "bin", "next");

const DEFAULT_HOST = "127.0.0.1";
const DEFAULT_PORT = "3000";
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1"]);
const SERVER_MODES = new Set(["dev", "start"]);
const BUILD_MODE = "build";

/**
 * 환경변수 하나를 읽습니다. 실제 환경변수, 루트의 .env 순서입니다.
 * @param {Record<string, string | undefined>} fileValues - .env에 적힌 값
 * @param {string} name - 환경변수 이름
 * @param {string} fallback - 어디에도 없을 때의 값
 * @returns {string} 읽은 값
 */
function readSetting(fileValues, name, fallback) {
  return process.env[name] || fileValues[name] || fallback;
}

/**
 * 실행기를 돌립니다.
 * @returns {void}
 */
function main() {
  // 1) 실행 방식(dev, start, build)을 확인합니다.
  const mode = process.argv[2];
  const isServerMode = SERVER_MODES.has(mode);
  if (!isServerMode && mode !== BUILD_MODE) {
    console.error("usage: node scripts/run-next.mjs <dev|start|build>");
    process.exit(2);
  }

  // 2) 서버를 띄울 때만 주소와 포트를 읽습니다. 이 PC 밖으로는 열지 않습니다(NF-08).
  const nextArguments = [NEXT_BIN, mode];
  if (isServerMode) {
    const fileValues = existsSync(ROOT_ENV_FILE)
      ? parseEnv(readFileSync(ROOT_ENV_FILE, "utf8"))
      : {};
    const host = readSetting(fileValues, "FRIDAY_WEB_HOST", DEFAULT_HOST);
    const port = readSetting(fileValues, "FRIDAY_WEB_PORT", DEFAULT_PORT);
    if (!LOOPBACK_HOSTS.has(host)) {
      console.error("FRIDAY_WEB_HOST must be a loopback address");
      process.exit(2);
    }
    nextArguments.push("--hostname", host, "--port", port);
  }

  // 3) Next.js를 띄우고, 끝나면 같은 종료 코드로 끝납니다.
  const child = spawn(process.execPath, nextArguments, {
    cwd: WEB_DIR,
    stdio: "inherit",
    // 이 PC 밖으로 사용 통계를 보내지 않게 합니다(온프레미스).
    env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1" },
  });
  child.on("exit", (code) => process.exit(code ?? 1));
}

main();
