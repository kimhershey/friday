/**
 * @file en.ts
 * @description 영어 화면 문구입니다. ko.ts와 같은 키 구조를 유지합니다.
 * @module i18n/locales/en
 */

import type { LocaleStrings } from "@/i18n/types";

export const en: LocaleStrings = {
  app: {
    name: "FRIDAY",
    description: "A voice AI assistant that runs on this PC",
  },
  hud: {
    system: {
      title: "SYSTEM",
      componentsLabel: "Components",
      components: {
        web: "Web server",
        backend: "Backend",
        database: "Database",
        hostAgent: "Host agent",
      },
      states: {
        ok: "OK",
        down: "Down",
        unknown: "Unknown",
      },
      summary: {
        loading: "Checking",
        allOk: "{count} OK",
        someDown: "{count} need attention",
        failed: "Could not load the status",
      },
    },
  },
  errors: {
    forbiddenRequest: "Only requests from this PC are accepted.",
    configInvalid: "The web server settings are not valid. Check the environment variables.",
    internal: "The request could not be handled.",
  },
};
