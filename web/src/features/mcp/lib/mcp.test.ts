/**
 * @file mcp.test.ts
 * @description MCP 서버 탭의 계산(목록 읽기, 서버의 상태, 적은 값 확인, 검토 요청 만들기)을 확인합니다.
 * @module features/mcp/lib/mcp.test
 */

import { describe, expect, it } from "vitest";

import { parseMcpServers } from "@/features/mcp/lib/mcpParse";
import {
  buildCreateBody,
  buildReviewItems,
  changedTools,
  commandLine,
  findDraftProblems,
  initialChoice,
  parseChoice,
  reviewOrder,
  serverBadge,
  splitEnvNames,
  unreviewedTools,
} from "@/features/mcp/lib/mcpView";
import type { McpServer, McpServerDraft, McpTool } from "@/features/mcp/types/mcp";

const HASH_A = "a".repeat(64);
const HASH_B = "b".repeat(64);

function toolJson(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    name: "search",
    qualified_name: "notes.search",
    title: null,
    description: "메모에서 낱말을 찾습니다.",
    input_schema: { type: "object", properties: { query: { type: "string" } } },
    output_schema: null,
    annotations: null,
    state: "unreviewed",
    grade: null,
    definition_hash: HASH_A,
    ...overrides,
  };
}

function serverJson(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "0b0e7a52-5a53-4d0e-9a55-0d6a6a2f1c11",
    name: "notes",
    transport: "stdio",
    executable: "npx",
    arguments: ["-y", "notes-server@1.2.3", "C:\\Users\\me\\My Notes"],
    env_names: ["NOTES_TOKEN"],
    uses_network: false,
    status: "review_needed",
    is_connected: true,
    reported_name: "notes",
    reported_version: "1.2.3",
    protocol_version: "2026-07-28",
    last_error: null,
    inspected_at: "2026-12-03T01:00:00Z",
    tools: [toolJson()],
    ...overrides,
  };
}

function readServer(overrides: Record<string, unknown> = {}): McpServer {
  const servers = parseMcpServers({ items: [serverJson(overrides)] });
  if (servers === null) {
    throw new Error("시험용 서버를 읽지 못했습니다");
  }
  return servers[0];
}

function tool(overrides: Record<string, unknown>): McpTool {
  return readServer({ tools: [toolJson(overrides)] }).tools[0];
}

const DRAFT: McpServerDraft = {
  name: "notes",
  command: 'npx -y notes-server@1.2.3 "C:\\Users\\me\\My Notes"',
  envNames: "",
  usesNetwork: false,
};

describe("parseMcpServers", () => {
  it("서버와 도구를 화면의 모양으로 읽는다", () => {
    const server = readServer();

    expect(server.name).toBe("notes");
    expect(server.envNames).toEqual(["NOTES_TOKEN"]);
    expect(server.tools[0]).toMatchObject({
      qualifiedName: "notes.search",
      state: "unreviewed",
      grade: null,
      definitionHash: HASH_A,
    });
  });

  it("하나라도 모양이 다르면 전체를 받지 않는다", () => {
    const good = serverJson();

    expect(parseMcpServers({ items: [good, serverJson({ status: "unknown" })] })).toBeNull();
    expect(parseMcpServers({ items: [serverJson({ tools: [toolJson({ grade: 4 })] })] })).toBeNull();
    expect(parseMcpServers({ items: [serverJson({ tools: [toolJson({ state: "open" })] })] })).toBeNull();
    expect(parseMcpServers({ items: "none" })).toBeNull();
    expect(parseMcpServers({ items: [] })).toEqual([]);
  });
});

describe("serverBadge", () => {
  it("꺼 둔 서버, 붙지 못한 서버, 검토할 서버, 붙어 있는 서버를 가린다", () => {
    expect(serverBadge(readServer({ status: "disabled", last_error: "x" }))).toBe("disabled");
    expect(serverBadge(readServer({ last_error: "서버를 띄우지 못했습니다" }))).toBe("failed");
    expect(serverBadge(readServer())).toBe("reviewNeeded");
    expect(serverBadge(readServer({ status: "enabled" }))).toBe("connected");
    expect(serverBadge(readServer({ status: "enabled", is_connected: false }))).toBe("idle");
  });
});

describe("도구 고르기", () => {
  it("막은 도구와 새 도구를 따로 고른다", () => {
    const server = readServer({
      status: "enabled",
      tools: [
        toolJson({ name: "a", state: "approved", grade: 0 }),
        toolJson({ name: "b", state: "changed", grade: 1 }),
        toolJson({ name: "c", state: "unreviewed" }),
        toolJson({ name: "d", state: "excluded" }),
      ],
    });

    expect(changedTools(server).map((item) => item.name)).toEqual(["b"]);
    expect(unreviewedTools(server).map((item) => item.name)).toEqual(["c"]);
  });
});

describe("reviewOrder", () => {
  it("정의가 바뀐 도구, 검토하지 않은 도구, 나머지 차례로 놓고 무리 안의 차례는 지킨다", () => {
    const server = readServer({
      tools: [
        toolJson({ name: "add", state: "approved", grade: 1 }),
        toolJson({ name: "crash", state: "excluded" }),
        toolJson({ name: "fresh", state: "unreviewed" }),
        toolJson({ name: "odd name", state: "unusable" }),
        toolJson({ name: "search", state: "changed", grade: 0 }),
        toolJson({ name: "later", state: "unreviewed" }),
      ],
    });

    expect(reviewOrder(server).map((item) => item.name)).toEqual([
      "search",
      "fresh",
      "later",
      "add",
      "crash",
      "odd name",
    ]);
    // 받은 목록은 건드리지 않습니다.
    expect(server.tools[0].name).toBe("add");
  });
});

describe("commandLine", () => {
  it("빈칸이 든 인자를 따옴표로 묶어 줄이지 않고 적는다", () => {
    expect(commandLine(readServer())).toBe('npx -y notes-server@1.2.3 "C:\\Users\\me\\My Notes"');
  });
});

describe("서버를 더할 때 적은 값", () => {
  it("환경변수의 이름을 쉼표와 빈칸으로 나누고 겹친 것을 뺀다", () => {
    expect(splitEnvNames(" NOTES_TOKEN, API_KEY\nNOTES_TOKEN ")).toEqual(["NOTES_TOKEN", "API_KEY"]);
    expect(splitEnvNames("")).toEqual([]);
  });

  it("맞게 적은 값에는 틀린 곳이 없다", () => {
    expect(findDraftProblems(DRAFT)).toEqual([]);
    expect(findDraftProblems({ ...DRAFT, envNames: "NOTES_TOKEN, API_KEY" })).toEqual([]);
  });

  it("이름, 명령, 환경변수의 이름이 틀린 곳을 알린다", () => {
    expect(findDraftProblems({ ...DRAFT, name: "Notes" })).toEqual(["name"]);
    expect(findDraftProblems({ ...DRAFT, name: "" })).toEqual(["name"]);
    expect(findDraftProblems({ ...DRAFT, command: "   " })).toEqual(["command"]);
    expect(findDraftProblems({ ...DRAFT, command: "a\nb" })).toEqual(["command"]);
    expect(findDraftProblems({ ...DRAFT, envNames: "NOT-A-NAME" })).toEqual(["envNames"]);
  });

  it("프라이데이 자신의 설정은 서버에 넘기지 못하게 한다", () => {
    expect(findDraftProblems({ ...DRAFT, envNames: "friday_database_password" })).toEqual([
      "reservedEnv",
    ]);
  });

  it("등록 요청에는 다듬은 값과 나눈 이름을 담는다", () => {
    const body = buildCreateBody({ ...DRAFT, name: " notes ", envNames: "A, B", usesNetwork: true });

    expect(body).toEqual({
      name: "notes",
      command: DRAFT.command,
      env_names: ["A", "B"],
      uses_network: true,
    });
  });
});

describe("검토", () => {
  it("승인한 도구는 그 등급, 제외한 도구는 쓰지 않음, 나머지는 비워 둔다", () => {
    expect(initialChoice(tool({ state: "approved", grade: 2 }))).toBe(2);
    expect(initialChoice(tool({ state: "excluded" }))).toBe("exclude");
    expect(initialChoice(tool({ state: "unreviewed" }))).toBe("undecided");
    // 정의가 바뀐 도구는 예전 등급이 있어도 사용자가 다시 고르게 합니다.
    expect(initialChoice(tool({ state: "changed", grade: 1 }))).toBe("undecided");
  });

  it("고르는 칸의 값을 읽는다", () => {
    expect(parseChoice("0")).toBe(0);
    expect(parseChoice("3")).toBe(3);
    expect(parseChoice("exclude")).toBe("exclude");
    expect(parseChoice("4")).toBe("undecided");
    expect(parseChoice("")).toBe("undecided");
  });

  it("고른 도구만, 본 정의의 해시와 함께 요청에 담는다", () => {
    const server = readServer({
      tools: [
        toolJson({ name: "search" }),
        toolJson({ name: "add_note", definition_hash: HASH_B }),
        toolJson({ name: "later" }),
        toolJson({ name: "broken", state: "unusable" }),
      ],
    });

    const items = buildReviewItems(server, { search: 0, add_note: "exclude", broken: 1 });

    expect(items).toEqual([
      { name: "search", use: true, grade: 0, definition_hash: HASH_A },
      { name: "add_note", use: false, grade: null, definition_hash: HASH_B },
    ]);
  });

  it("이미 그렇게 정해져 있는 도구는 다시 보내지 않는다", () => {
    const server = readServer({
      status: "enabled",
      tools: [
        toolJson({ name: "search", state: "approved", grade: 0 }),
        toolJson({ name: "add_note", state: "approved", grade: 1 }),
      ],
    });

    expect(buildReviewItems(server, {})).toEqual([]);
    expect(buildReviewItems(server, { search: 0, add_note: 2 })).toEqual([
      { name: "add_note", use: true, grade: 2, definition_hash: HASH_A },
    ]);
  });
});
