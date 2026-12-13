/**
 * @file chat.ts
 * @description 대화 판이 다루는 대화, 메시지, 답의 스트림 사건의 타입입니다.
 * @module features/chat/types/chat
 */

/** 메시지의 역할. notice는 턴을 멈췄다는 알림입니다. */
export const CHAT_ROLES = ["user", "assistant", "notice"] as const;

export type ChatRole = (typeof CHAT_ROLES)[number];

/** 멈춘 보고의 갈래: 마친 일, 실패한 일, 하다가 멈춘 일, 하지 않은 일. 화면에 적는 순서입니다. */
export const STOP_REPORT_KINDS = ["done", "failed", "unfinished", "skipped"] as const;

export type StopReportKind = (typeof STOP_REPORT_KINDS)[number];

/** 턴을 멈출 때까지 도구로 한 일의 이름(AG-03). */
export type StopReport = Record<StopReportKind, string[]>;

/** 답을 만들 때 찾아본 웹 자료 하나(WB-01). */
export type SourceLink = {
  /** 자료의 이름(페이지의 제목) */
  title: string;
  /** 자료의 주소 */
  url: string;
};

/** 화면에 보이는 메시지 하나. */
export type ChatMessage = {
  id: string;
  role: ChatRole;
  /** 사용자의 말이나 모델의 답 */
  text: string;
  /** 답하는 중에 멈춘 메시지인지 */
  interrupted: boolean;
  /** 말로 한 입력인지. 글로 입력했으면 false */
  isSpoken: boolean;
  /** 턴을 멈춘 알림이면, 그때까지 한 일. 그 밖의 메시지는 null */
  stopReport: StopReport | null;
  /** 답을 만들 때 찾아본 웹 자료. 없으면 빈 목록 */
  sources: SourceLink[];
  /** 만든 시각(ISO 8601) */
  createdAt: string;
};

/** 대화 목록의 한 줄. */
export type ConversationSummary = {
  id: string;
  title: string | null;
  updatedAt: string;
};

/** 대화 하나와 그 메시지. */
export type ConversationMessages = {
  conversation: ConversationSummary;
  messages: ChatMessage[];
  /** 백엔드에서 이 대화의 턴이 아직 돌고 있는지. 멈춘 직후에는 저장이 끝날 때까지 true */
  isAnswering: boolean;
};

/** 답을 보내는 스트림의 사건 가운데 화면이 쓰는 것. */
export type TurnEvent =
  | { type: "turn.started"; modelName: string }
  | { type: "answer.delta"; text: string }
  | { type: "answer.restarted" }
  | {
      type: "turn.completed";
      /** 어떻게 끝났는지(completed, limit_reached, failed) */
      outcome: string;
      /** 한도나 오류로 멈췄으면 그 까닭의 코드 */
      stopReason: string | null;
      userMessage: ChatMessage | null;
      assistantMessage: ChatMessage | null;
    };

/** 대화 판의 진행 상태. */
export type ChatPhase = "loading" | "idle" | "sending" | "streaming";

/** 대화 판이 그리는 상태 전체. */
export type ChatState = {
  phase: ChatPhase;
  conversationId: string | null;
  messages: ChatMessage[];
  /** 보냈지만 아직 저장되었다는 답을 받지 못한 사용자의 말 */
  pendingText: string | null;
  /** 그 말이 말로 한 입력인지 */
  isPendingSpoken: boolean;
  /** 지금 받고 있는 답 */
  draftAnswer: string;
  /** 화면에 알릴 오류나 멈춘 까닭의 코드 */
  noticeCode: string | null;
};

/** 말로 시작한 턴의 지금 모습. 음성 상태 스트림이 알려 줍니다(UI-01). */
export type SpokenTurn = {
  /** 턴을 붙인 대화의 번호 */
  conversationId: string;
  /** 대화 안에서의 턴 번호 */
  turnIndex: number;
  /** 알아들음, 답이 나오는 중, 끝나서 기록됨 */
  phase: "heard" | "answering" | "done";
  /** 알아들은 사용자의 말 */
  userText: string;
  /** 지금까지 만든 답 */
  answerText: string;
};

/** 화면의 다른 곳이 대화 판에 대신 적어 달라고 한 말(예: 작업 창의 절차 실행 단추). */
export type ChatRequest = {
  /** 요청마다 다른 번호. 같은 말을 두 번 보내지 않는 데 씁니다. */
  id: number;
  /** 사용자가 적은 것처럼 보낼 말 */
  text: string;
};

/** 대화 판을 넓혀 보는지와 그것을 바꾸는 동작. 판을 놓는 쪽(주 화면)이 자리의 크기를 바꿉니다. */
export type ChatExpansion = {
  isExpanded: boolean;
  onToggle: () => void;
};

/** 브라우저가 웹 서버를 부른 결과. 실패하면 오류 코드를 담습니다. */
export type ChatResult<T> = { ok: true; value: T } | { ok: false; code: string };
