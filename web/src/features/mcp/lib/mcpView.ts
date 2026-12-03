/**
 * @file mcpView.ts
 * @description MCP 서버 탭에 보일 값의 계산 — 서버의 상태, 실행 명령의 표시, 적은 값의 확인, 검토 요청 만들기.
 * @module features/mcp/lib/mcpView
 */

import {
  MCP_GRADES,
  type McpChoice,
  type McpChoices,
  type McpDraftProblem,
  type McpGrade,
  type McpReviewItem,
  type McpServer,
  type McpServerBadge,
  type McpServerDraft,
  type McpTool,
} from "@/features/mcp/types/mcp";

/** 서버 이름: 영문 소문자로 시작, 영문 소문자·숫자·밑줄·붙임표, 32자까지(백엔드와 같은 규칙). */
const SERVER_NAME_PATTERN = /^[a-z][a-z0-9_-]{0,31}$/;
const ENV_NAME_PATTERN = /^[A-Za-z_][A-Za-z0-9_]{0,127}$/;
/** 프라이데이 자신의 설정이 든 환경변수의 앞머리. 서버에 넘기지 않습니다. */
const RESERVED_ENV_PREFIX = "FRIDAY_";
const MAX_COMMAND_CHARACTERS = 2000;
const MAX_ENV_NAMES = 16;
const SCHEMA_INDENT = 2;

/**
 * 서버 카드의 머리에 보일 상태를 정합니다.
 * @param {McpServer} server - 등록한 서버
 * @returns {McpServerBadge} 꺼 둠, 붙지 못함, 검토 필요, 연결됨, 쓸 때 띄움 가운데 하나
 */
export function serverBadge(server: McpServer): McpServerBadge {
  if (server.status === "disabled") {
    return "disabled";
  }
  if (server.lastError !== null) {
    return "failed";
  }
  if (server.status === "review_needed") {
    return "reviewNeeded";
  }
  return server.isConnected ? "connected" : "idle";
}

/**
 * 정의가 바뀌어 막은 도구를 고릅니다.
 * @param {McpServer} server - 등록한 서버
 * @returns {McpTool[]} 막은 도구
 */
export function changedTools(server: McpServer): McpTool[] {
  return server.tools.filter((tool) => tool.state === "changed");
}

/**
 * 쓰는 중인 서버에서 아직 검토하지 않은 도구(새로 생긴 도구)를 고릅니다.
 * @param {McpServer} server - 등록한 서버
 * @returns {McpTool[]} 검토하지 않은 도구
 */
export function unreviewedTools(server: McpServer): McpTool[] {
  return server.tools.filter((tool) => tool.state === "unreviewed");
}

/** 검토 화면에서 먼저 보일 차례. 사용자가 정해 줘야 하는 것이 앞에 옵니다. */
const REVIEW_ORDER: Record<McpTool["state"], number> = {
  changed: 0,
  unreviewed: 1,
  approved: 2,
  excluded: 2,
  unusable: 3,
};

/**
 * 검토 화면에 보일 차례로 도구를 늘어놓습니다. 정의가 바뀐 도구, 아직 검토하지 않은 도구, 나머지 차례이고 같은 무리 안에서는 받은 차례를 지킵니다.
 * @param {McpServer} server - 서버
 * @returns {McpTool[]} 차례를 맞춘 도구의 목록
 */
export function reviewOrder(server: McpServer): McpTool[] {
  return server.tools
    .map((tool, index) => ({ tool, index }))
    .sort((a, b) => REVIEW_ORDER[a.tool.state] - REVIEW_ORDER[b.tool.state] || a.index - b.index)
    .map((entry) => entry.tool);
}

/**
 * 서버를 띄우는 명령을 한 줄로 적습니다. 빈칸이 든 인자는 따옴표로 묶어, 줄이지 않고 보입니다.
 * @param {McpServer} server - 등록한 서버
 * @returns {string} 실행 파일과 인자
 */
export function commandLine(server: McpServer): string {
  const parts = [server.executable, ...server.arguments];
  return parts.map((part) => (/\s/.test(part) || part === "" ? `"${part}"` : part)).join(" ");
}

/**
 * 적은 환경변수의 이름들을 나눕니다. 쉼표와 빈칸으로 나누고 겹친 것은 뺍니다.
 * @param {string} text - 사용자가 적은 글
 * @returns {string[]} 이름들(적은 순서)
 */
export function splitEnvNames(text: string): string[] {
  const names = text.split(/[\s,]+/).filter((name) => name !== "");
  return [...new Set(names)];
}

/**
 * 서버를 더하는 칸에 적은 값에서 틀린 곳을 찾습니다. 백엔드도 같은 규칙으로 다시 확인합니다.
 * @param {McpServerDraft} draft - 적은 값
 * @returns {McpDraftProblem[]} 틀린 곳. 없으면 빈 목록
 */
export function findDraftProblems(draft: McpServerDraft): McpDraftProblem[] {
  const problems: McpDraftProblem[] = [];
  if (!SERVER_NAME_PATTERN.test(draft.name.trim())) {
    problems.push("name");
  }
  const command = draft.command.trim();
  if (command === "" || command.length > MAX_COMMAND_CHARACTERS || /[\r\n]/.test(command)) {
    problems.push("command");
  }
  const envNames = splitEnvNames(draft.envNames);
  const hasBadName = envNames.some((name) => !ENV_NAME_PATTERN.test(name));
  if (hasBadName || envNames.length > MAX_ENV_NAMES) {
    problems.push("envNames");
  }
  if (envNames.some((name) => name.toUpperCase().startsWith(RESERVED_ENV_PREFIX))) {
    problems.push("reservedEnv");
  }
  return problems;
}

/**
 * 서버 등록 요청의 내용을 만듭니다.
 * @param {McpServerDraft} draft - 확인을 마친 값
 * @returns {Record<string, unknown>} 백엔드가 받는 모양
 */
export function buildCreateBody(draft: McpServerDraft): Record<string, unknown> {
  return {
    name: draft.name.trim(),
    command: draft.command.trim(),
    env_names: splitEnvNames(draft.envNames),
    uses_network: draft.usesNetwork,
  };
}

/**
 * 검토 화면을 열 때 도구마다 골라져 있을 값을 정합니다.
 *
 * 승인한 도구는 그 등급, 제외한 도구는 쓰지 않음입니다. 검토 전이거나 정의가 바뀐 도구는
 * 사용자가 직접 고르도록 비워 둡니다.
 * @param {McpTool} tool - 서버의 도구
 * @returns {McpChoice} 처음에 골라져 있을 값
 */
export function initialChoice(tool: McpTool): McpChoice {
  if (tool.state === "approved" && tool.grade !== null) {
    return tool.grade;
  }
  if (tool.state === "excluded") {
    return "exclude";
  }
  return "undecided";
}

/**
 * 고른 값이 등급인지 봅니다.
 * @param {McpChoice} choice - 고른 값
 * @returns {boolean} 0~3의 등급이면 true
 */
function isGradeChoice(choice: McpChoice): choice is McpGrade {
  return typeof choice === "number";
}

/**
 * 고르는 칸의 값(글)을 고른 것으로 읽습니다.
 * @param {string} value - 칸의 값
 * @returns {McpChoice} 등급, 쓰지 않음, 아직 고르지 않음
 */
export function parseChoice(value: string): McpChoice {
  if (value === "exclude") {
    return "exclude";
  }
  const grade = MCP_GRADES.find((item) => String(item) === value);
  return grade ?? "undecided";
}

/**
 * 검토 요청에 담을 도구를 만듭니다. 쓸 수 없는 도구와 고르지 않은 도구,
 * 이미 그렇게 정해져 있는 도구는 담지 않습니다.
 * @param {McpServer} server - 검토하는 서버
 * @param {McpChoices} choices - 도구 이름별로 고른 것
 * @returns {McpReviewItem[]} 요청에 담을 도구. 바꿀 것이 없으면 빈 목록
 */
export function buildReviewItems(server: McpServer, choices: McpChoices): McpReviewItem[] {
  const items: McpReviewItem[] = [];
  for (const tool of server.tools) {
    const choice = choices[tool.name] ?? initialChoice(tool);
    const isSame = choice === initialChoice(tool);
    if (tool.state === "unusable" || choice === "undecided" || isSame) {
      continue;
    }
    items.push({
      name: tool.name,
      use: isGradeChoice(choice),
      grade: isGradeChoice(choice) ? choice : null,
      definition_hash: tool.definitionHash,
    });
  }
  return items;
}

/**
 * 도구의 입력 형식을 읽기 좋게 적습니다.
 * @param {Record<string, unknown>} schema - JSON 스키마
 * @returns {string} 들여 쓴 JSON
 */
export function formatSchema(schema: Record<string, unknown>): string {
  return JSON.stringify(schema, null, SCHEMA_INDENT);
}
