/**
 * @file voiceStatusClient.ts
 * @description 브라우저가 웹 서버(BFF)의 상태 스트림을 받고, 화면 모드를 바꾸고, 말하기를 멈춥니다.
 * @module features/voice-status/services/voiceStatusClient
 */

import { JSON_HEADERS, parseResult, requestJson } from "@/common/services/bffClient";
import type { ApiResult } from "@/common/types/api";
import {
  parseLevelSample,
  parseScreenMode,
  parseSecondaryView,
  parseVoiceStatus,
  parseVoiceTurn,
} from "@/features/voice-status/lib/voiceStatusParse";
import type {
  LevelSample,
  ScreenMode,
  SecondaryView,
  VoiceStatus,
  VoiceTurn,
} from "@/features/voice-status/types/voiceStatus";

const STREAM_API_PATH = "/api/voice-status/stream";
const SCREEN_MODE_API_PATH = "/api/display/mode";
const SECONDARY_VIEW_API_PATH = "/api/display/secondary-view";
const VOICE_STOP_API_PATH = "/api/voice-session/stop";

/** 스트림이 닫혔을 때 다시 열기까지 기다리는 시간(ms). */
const RECONNECT_DELAY_MS = 3000;

/** 스트림의 사건 이름. 백엔드(backend/app/schemas/voice_status.py)와 같습니다. */
const EVENT_VOICE = "voice";
const EVENT_DISPLAY = "display";
const EVENT_LEVEL = "level";
const EVENT_TURN = "turn";

export type VoiceStatusStreamHandlers = {
  /** 음성 상태가 왔을 때 */
  onVoice: (status: VoiceStatus) => void;
  /** 화면 모드가 왔을 때 */
  onScreenMode: (mode: ScreenMode) => void;
  /** 보조 모니터에 띄울 것이 왔을 때(UI-11) */
  onSecondaryView: (view: SecondaryView) => void;
  /** 소리 크기 측정값이 왔을 때(초당 30번까지) */
  onLevel: (sample: LevelSample) => void;
  /** 말로 시작한 턴의 모습이 바뀌었을 때 */
  onTurn: (turn: VoiceTurn) => void;
  /** 스트림이 끊겼을 때. 다시 이어지면 onVoice가 먼저 불립니다. */
  onDown: () => void;
  /**
   * 같은 스트림으로 오는 다른 기능의 사건. 사건 이름마다 내용(JSON)을 그대로 넘깁니다.
   * 모양은 받는 기능이 확인합니다.
   */
  extraEvents?: StatusEventHandlers;
};

/** 사건 이름과, 그 사건의 내용을 받는 함수. */
export type StatusEventHandlers = Readonly<Record<string, (data: unknown) => void>>;

/**
 * 사건의 내용을 JSON으로 읽어 정해진 모양으로 바꿉니다.
 * @param {Event} event - 스트림에서 받은 사건
 * @param {(data: unknown) => T | null} parse - 모양을 확인해 읽는 함수
 * @returns {T | null} 읽은 값. 읽지 못하면 null
 */
function readEvent<T>(event: Event, parse: (data: unknown) => T | null): T | null {
  const raw: unknown = (event as MessageEvent).data;
  if (typeof raw !== "string") {
    return null;
  }
  try {
    return parse(JSON.parse(raw));
  } catch {
    return null;
  }
}

/**
 * 상태 스트림을 열고, 끊기면 다시 엽니다.
 * @param {VoiceStatusStreamHandlers} handlers - 사건마다 불릴 함수
 * @returns {() => void} 스트림을 닫는 함수
 */
export function openVoiceStatusStream(handlers: VoiceStatusStreamHandlers): () => void {
  let source: EventSource | null = null;
  let retryTimer: number | null = null;
  let isClosed = false;

  const connect = (): void => {
    const stream = new EventSource(STREAM_API_PATH);
    source = stream;

    // 사건마다 모양을 확인하고, 읽은 것만 넘깁니다.
    stream.addEventListener(EVENT_VOICE, (event) => {
      const status = readEvent(event, parseVoiceStatus);
      if (status !== null) {
        handlers.onVoice(status);
      }
    });
    stream.addEventListener(EVENT_DISPLAY, (event) => {
      const mode = readEvent(event, parseScreenMode);
      if (mode !== null) {
        handlers.onScreenMode(mode);
      }
      const secondaryView = readEvent(event, parseSecondaryView);
      if (secondaryView !== null) {
        handlers.onSecondaryView(secondaryView);
      }
    });
    stream.addEventListener(EVENT_LEVEL, (event) => {
      const sample = readEvent(event, parseLevelSample);
      if (sample !== null) {
        handlers.onLevel(sample);
      }
    });

    stream.addEventListener(EVENT_TURN, (event) => {
      const turn = readEvent(event, parseVoiceTurn);
      if (turn !== null) {
        handlers.onTurn(turn);
      }
    });

    // 다른 기능의 사건은 내용을 읽기만 해서 그대로 넘깁니다.
    for (const [name, handle] of Object.entries(handlers.extraEvents ?? {})) {
      stream.addEventListener(name, (event) => {
        const data = readEvent<{ value: unknown }>(event, (value) => ({ value }));
        if (data !== null) {
          handle(data.value);
        }
      });
    }

    // 끊기면 알리고, 브라우저가 스스로 다시 잇지 않는 경우(오류 상태의 답)에는 직접 다시 엽니다.
    stream.addEventListener("error", () => {
      handlers.onDown();
      if (stream.readyState !== EventSource.CLOSED || isClosed) {
        return;
      }
      retryTimer = window.setTimeout(connect, RECONNECT_DELAY_MS);
    });
  };

  connect();

  return () => {
    isClosed = true;
    if (retryTimer !== null) {
      window.clearTimeout(retryTimer);
    }
    source?.close();
  };
}

/**
 * 화면 모드를 바꿉니다. 바뀐 모드는 상태 스트림으로도 옵니다.
 * @param {ScreenMode} mode - 바꿀 화면 모드
 * @returns {Promise<ApiResult<ScreenMode>>} 바꾼 뒤의 모드 또는 오류 코드
 */
export async function requestScreenMode(mode: ScreenMode): Promise<ApiResult<ScreenMode>> {
  const result = await requestJson(SCREEN_MODE_API_PATH, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify({ mode }),
  });
  return parseResult(result, parseScreenMode);
}

/**
 * 보조 모니터에 띄울 것을 바꿉니다. 바뀐 값은 상태 스트림으로도 옵니다.
 * @param {SecondaryView} view - 보조 모니터에 띄울 것
 * @returns {Promise<ApiResult<SecondaryView>>} 바꾼 뒤의 값 또는 오류 코드
 */
export async function requestSecondaryView(view: SecondaryView): Promise<ApiResult<SecondaryView>> {
  const result = await requestJson(SECONDARY_VIEW_API_PATH, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify({ view }),
  });
  return parseResult(result, parseSecondaryView);
}

/**
 * 프라이데이의 말하기와 답 만들기를 멈춥니다(정지 단추). 하던 것이 없으면 아무 일도 일어나지 않습니다.
 * @returns {Promise<boolean>} 웹 서버가 받아들였으면 true
 */
export async function requestVoiceStop(): Promise<boolean> {
  const result = await requestJson(VOICE_STOP_API_PATH, { method: "POST" });
  return result.ok;
}
