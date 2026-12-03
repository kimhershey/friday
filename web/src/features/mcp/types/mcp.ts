/**
 * @file mcp.ts
 * @description 도구 창(FW-06)의 MCP 서버 탭이 보이는 서버와 도구의 모양입니다. 상태의 이름은 백엔드와 같습니다.
 * @module features/mcp/types/mcp
 */

/** 서버의 상태: 검토 필요, 쓰는 중, 꺼 둠. */
export const MCP_SERVER_STATUSES = ["review_needed", "enabled", "disabled"] as const;

export type McpServerStatus = (typeof MCP_SERVER_STATUSES)[number];

/** 도구의 상태: 검토 전, 승인, 제외, 정의가 바뀌어 막음, 쓸 수 없는 모양. */
export const MCP_TOOL_STATES = ["unreviewed", "approved", "excluded", "changed", "unusable"] as const;

export type McpToolState = (typeof MCP_TOOL_STATES)[number];

/** 사용자가 MCP 도구에 정할 수 있는 등급(0~3). 금지 등급은 고르지 않습니다. */
export const MCP_GRADES = [0, 1, 2, 3] as const;

export type McpGrade = (typeof MCP_GRADES)[number];

/** MCP 서버가 알려 준 도구 하나와 검토 결과. */
export type McpTool = {
  /** 서버가 알려 준 도구 이름 */
  name: string;
  /** 모델이 부르는 이름(서버 이름을 앞에 붙인 것) */
  qualifiedName: string;
  /** 서버가 붙인 사람이 읽는 이름 */
  title: string | null;
  /** 설명의 전문 */
  description: string;
  /** 인자의 JSON 스키마 */
  inputSchema: Record<string, unknown>;
  /** 서버가 붙인 주석. 참고로만 보이고 등급에는 쓰지 않습니다. */
  annotations: Record<string, unknown> | null;
  state: McpToolState;
  /** 사용자가 정한 등급. 정한 적이 없으면 null */
  grade: McpGrade | null;
  /** 마지막으로 조회한 정의의 해시. 검토하며 본 정의를 가리키는 데 씁니다. */
  definitionHash: string;
};

/** 등록한 MCP 서버 하나. */
export type McpServer = {
  id: string;
  /** 사용자가 붙인 이름. 도구 이름의 앞머리가 됩니다. */
  name: string;
  /** 서버를 띄우는 실행 파일과 인자 */
  executable: string;
  arguments: string[];
  /** 서버에 넘겨주는 환경변수의 이름 */
  envNames: string[];
  /** PC 밖과 통신한다고 표시했는지 */
  usesNetwork: boolean;
  status: McpServerStatus;
  /** 서버 프로세스가 지금 떠서 붙어 있는지 */
  isConnected: boolean;
  /** 서버가 스스로 알린 이름과 버전 */
  reportedName: string | null;
  reportedVersion: string | null;
  /** 마지막으로 조회하다 난 오류 */
  lastError: string | null;
  tools: McpTool[];
};

/** 서버 카드의 머리에 보이는 상태의 종류. */
export type McpServerBadge = "connected" | "idle" | "reviewNeeded" | "disabled" | "failed";

/** 서버를 더할 때 적는 값. */
export type McpServerDraft = {
  name: string;
  command: string;
  /** 넘겨줄 환경변수의 이름들(쉼표나 빈칸으로 나눠 적음) */
  envNames: string;
  usesNetwork: boolean;
};

/** 서버를 더하는 칸에서 틀린 곳. */
export type McpDraftProblem = "name" | "command" | "envNames" | "reservedEnv";

/** 검토에서 도구 하나에 고른 것: 등급, 쓰지 않음, 아직 고르지 않음. */
export type McpChoice = McpGrade | "exclude" | "undecided";

/** 도구 이름별로 고른 것. */
export type McpChoices = Readonly<Record<string, McpChoice>>;

/** 검토 요청에 담는 도구 하나. */
export type McpReviewItem = {
  name: string;
  use: boolean;
  grade: McpGrade | null;
  definition_hash: string;
};
