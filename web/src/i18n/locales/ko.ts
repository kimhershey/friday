/**
 * @file ko.ts
 * @description 한국어 화면 문구입니다. en.ts와 같은 키 구조를 유지합니다.
 * @module i18n/locales/ko
 */

export const ko = {
  app: {
    name: "FRIDAY",
    description: "이 PC에서 돌아가는 음성 AI 비서",
  },
  hud: {
    system: {
      title: "시스템",
      componentsLabel: "구성 요소",
      components: {
        web: "웹 서버",
        backend: "백엔드",
        database: "데이터베이스",
        hostAgent: "호스트 에이전트",
      },
      states: {
        ok: "정상",
        down: "멈춤",
        unknown: "확인 안 됨",
      },
      summary: {
        loading: "확인 중",
        allOk: "{count}종 정상",
        someDown: "{count}종 확인 필요",
        failed: "상태를 가져오지 못했습니다",
      },
    },
  },
  errors: {
    forbiddenRequest: "이 PC 안에서 온 요청만 받습니다.",
    configInvalid: "웹 서버의 설정이 올바르지 않습니다. 환경변수를 확인해 주세요.",
    internal: "요청을 처리하지 못했습니다.",
  },
} as const;
