/**
 * @file voiceStatus.ts
 * @description 음성 상태 표시(WEB-STAT)의 타입 — 음성 상태, 화면 모드, 소리 크기 측정값입니다.
 * @module features/voice-status/types/voiceStatus
 *
 * 낱말은 백엔드(shared/domain/voice.py, shared/domain/display.py)와 같습니다.
 */

/** 화면에 알리는 음성 상태(UI-02). 후속 대기는 listening에 남은 시간을 붙여 알립니다. */
export const VOICE_STATES = [
  "idle",
  "listening",
  "thinking",
  "speaking",
  "working",
  "approval",
  "muted",
  "unavailable",
] as const;

export type VoiceState = (typeof VOICE_STATES)[number];

/** 소리 크기를 잰 곳. 듣는 중에는 마이크, 말하는 중에는 스피커로 나가는 음성입니다. */
export const LEVEL_SOURCES = ["microphone", "speaker"] as const;

export type LevelSource = (typeof LEVEL_SOURCES)[number];

/** 측정값 하나에 담긴 주파수 대역의 수. */
export const LEVEL_BAND_COUNT = 16;

/** 측정값의 가장 큰 값. */
export const LEVEL_MAX = 255;

/** 프라이데이 화면의 모드(UI-13). */
export const SCREEN_MODES = ["minimized", "maximized"] as const;

export type ScreenMode = (typeof SCREEN_MODES)[number];

/** 보조 모니터에 띄울 것(UI-11): 작업과 활동 기록의 판, 조작 중인 창의 표시만, 띄우지 않음. */
export const SECONDARY_VIEWS = ["panels", "mark_only", "none"] as const;

export type SecondaryView = (typeof SECONDARY_VIEWS)[number];

/** 보조 모니터에 띄울 것과 그것을 바꾸는 동작. 설정 창의 화면 탭까지 넘깁니다. */
export type SecondaryViewControl = {
  /** 지금 고른 것. 아직 듣지 못했으면 null */
  view: SecondaryView | null;
  /** 고른 것을 바꿉니다. */
  change: (view: SecondaryView) => void;
};

/** 지금 수행하는 일(AG-02). */
export type WorkStatus = {
  /** 사용자에게 보이는 일의 이름 */
  title: string;
  /** 수행을 시작한 시각(ISO 8601) */
  startedAt: string;
};

export type VoiceStatus = {
  /** 지금의 음성 상태 */
  state: VoiceState;
  /** 후속 대기 중이면 호출어 없이 기다리는 시간(초). 그 밖에는 null */
  followUpSeconds: number | null;
  /** 수행 중이면 지금 하는 일. 그 밖에는 null */
  work: WorkStatus | null;
  /** 호출어 모델을 내려받고 읽는 중이라 아직 호출어를 듣지 못하면 true */
  wakePreparing: boolean;
};

export type LevelSample = {
  /** 잰 곳 */
  source: LevelSource;
  /** 전체 크기(0~255) */
  overall: number;
  /** 낮은 대역부터 높은 대역까지의 크기(0~255) */
  bands: readonly number[];
};

/** 받은 측정값과 받은 때. 받은 때로 값이 낡았는지 봅니다. */
export type LevelReading = {
  sample: LevelSample;
  /** 받은 때(performance.now()의 ms) */
  receivedAtMs: number;
};

export type VoiceStatusSnapshot = {
  voice: VoiceStatus;
  screenMode: ScreenMode;
};

/** 상태 스트림이 닿지 않을 때 화면에 보이는 상태. */
export const UNAVAILABLE_STATUS: VoiceStatus = {
  state: "unavailable",
  followUpSeconds: null,
  work: null,
  wakePreparing: false,
};

/** 호출 전이라 최소화·음성 모드에서 마크를 띄우지 않는 상태(대기, 음소거, 연결 끊김). */
export const QUIET_STATES: readonly VoiceState[] = ["idle", "muted", "unavailable"];

export const VOICE_TURN_PHASES = ["heard", "answering", "done"] as const;

/** 말로 시작한 턴이 어디까지 왔는지: 알아들음, 답이 나오는 중, 끝나서 기록됨. */
export type VoiceTurnPhase = (typeof VOICE_TURN_PHASES)[number];

/** 말로 시작한 턴의 지금 모습. 대화 판이 이것으로 음성 대화를 바로 보입니다(UI-01). */
export type VoiceTurn = {
  /** 턴을 붙인 대화의 번호 */
  conversationId: string;
  /** 대화 안에서의 턴 번호 */
  turnIndex: number;
  phase: VoiceTurnPhase;
  /** 알아들은 사용자의 말 */
  userText: string;
  /** 지금까지 만든 답 */
  answerText: string;
};
