/**
 * @file mcpParse.ts
 * @description 웹 서버가 준 MCP 서버 목록의 JSON을 확인해 화면에서 쓰는 모양으로 읽습니다.
 * @module features/mcp/lib/mcpParse
 */

import { isRecord } from "@/common/lib/apiError";
import {
  MCP_GRADES,
  MCP_SERVER_STATUSES,
  MCP_TOOL_STATES,
  type McpGrade,
  type McpServer,
  type McpServerStatus,
  type McpTool,
  type McpToolState,
} from "@/features/mcp/types/mcp";

function isServerStatus(value: unknown): value is McpServerStatus {
  return typeof value === "string" && (MCP_SERVER_STATUSES as readonly string[]).includes(value);
}

function isToolState(value: unknown): value is McpToolState {
  return typeof value === "string" && (MCP_TOOL_STATES as readonly string[]).includes(value);
}

function isGrade(value: unknown): value is McpGrade {
  return typeof value === "number" && (MCP_GRADES as readonly number[]).includes(value);
}

function isStringOrNull(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isStringList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

/**
 * 도구 하나를 읽습니다.
 * @param {unknown} data - 도구 하나의 JSON
 * @returns {McpTool | null} 읽은 도구. 모양이 다르면 null
 */
export function parseMcpTool(data: unknown): McpTool | null {
  if (!isRecord(data)) {
    return null;
  }
  const { name, title, description, state, grade, annotations } = data;
  const { qualified_name: qualifiedName, input_schema: inputSchema } = data;
  const { definition_hash: definitionHash } = data;
  if (typeof name !== "string" || typeof qualifiedName !== "string") {
    return null;
  }
  if (!isStringOrNull(title) || typeof description !== "string") {
    return null;
  }
  if (!isRecord(inputSchema) || typeof definitionHash !== "string" || !isToolState(state)) {
    return null;
  }
  const hasGrade = grade !== null && grade !== undefined;
  if (hasGrade && !isGrade(grade)) {
    return null;
  }
  return {
    name,
    qualifiedName,
    title,
    description,
    inputSchema,
    annotations: isRecord(annotations) ? annotations : null,
    state,
    grade: hasGrade ? grade : null,
    definitionHash,
  };
}

/**
 * 도구의 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다.
 * @param {unknown} data - 도구 목록의 JSON
 * @returns {McpTool[] | null} 읽은 목록. 모양이 다르면 null
 */
function parseMcpTools(data: unknown): McpTool[] | null {
  if (!Array.isArray(data)) {
    return null;
  }
  const tools: McpTool[] = [];
  for (const entry of data) {
    const tool = parseMcpTool(entry);
    if (tool === null) {
      return null;
    }
    tools.push(tool);
  }
  return tools;
}

/**
 * 서버 하나를 읽습니다.
 * @param {unknown} data - 서버 하나의 JSON
 * @returns {McpServer | null} 읽은 서버. 모양이 다르면 null
 */
export function parseMcpServer(data: unknown): McpServer | null {
  if (!isRecord(data)) {
    return null;
  }
  const { id, name, executable, status } = data;
  const { env_names: envNames, uses_network: usesNetwork, is_connected: isConnected } = data;
  const { reported_name: reportedName, reported_version: reportedVersion } = data;
  const { last_error: lastError } = data;
  if (typeof id !== "string" || typeof name !== "string" || typeof executable !== "string") {
    return null;
  }
  if (!isStringList(data.arguments) || !isStringList(envNames) || !isServerStatus(status)) {
    return null;
  }
  if (typeof usesNetwork !== "boolean" || typeof isConnected !== "boolean") {
    return null;
  }
  if (!isStringOrNull(reportedName) || !isStringOrNull(reportedVersion)) {
    return null;
  }
  if (!isStringOrNull(lastError)) {
    return null;
  }
  const tools = parseMcpTools(data.tools);
  if (tools === null) {
    return null;
  }
  return {
    id,
    name,
    executable,
    arguments: data.arguments,
    envNames,
    usesNetwork,
    status,
    isConnected,
    reportedName,
    reportedVersion,
    lastError,
    tools,
  };
}

/**
 * 서버의 목록을 읽습니다. 하나라도 모양이 다르면 전체를 받지 않습니다(검토 상태를 틀리게 보이지 않기 위해).
 * @param {unknown} data - 목록의 JSON
 * @returns {McpServer[] | null} 읽은 목록(이름 순서). 모양이 다르면 null
 */
export function parseMcpServers(data: unknown): McpServer[] | null {
  if (!isRecord(data) || !Array.isArray(data.items)) {
    return null;
  }
  const servers: McpServer[] = [];
  for (const entry of data.items) {
    const server = parseMcpServer(entry);
    if (server === null) {
      return null;
    }
    servers.push(server);
  }
  return servers;
}
