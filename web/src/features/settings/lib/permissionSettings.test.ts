/**
 * @file permissionSettings.test.ts
 * @description 권한 설정을 읽고, 고르는 칸의 값과 더할 주소를 계산하는 것을 확인합니다.
 * @module features/settings/lib/permissionSettings.test
 */

import { describe, expect, it } from "vitest";

import {
  findHostProblem,
  parsePermissionSettings,
  sanitizePermissionPatch,
  waitOptions,
  withHost,
  withoutHost,
} from "@/features/settings/lib/permissionSettings";
import type { PermissionSettings } from "@/features/settings/types/permissionSettings";

const JSON_SETTINGS = {
  approval_wait_seconds: 90,
  approval_wait_choices: [60, 90, 120],
  fixed_internal_hosts: ["localhost"],
  internal_hosts: ["router.home"],
};

const SETTINGS: PermissionSettings = {
  approvalWaitSeconds: 90,
  approvalWaitChoices: [60, 90, 120],
  fixedInternalHosts: ["localhost"],
  internalHosts: ["router.home"],
};

describe("parsePermissionSettings", () => {
  it("기다리는 시간과 내부 주소를 읽는다", () => {
    expect(parsePermissionSettings(JSON_SETTINGS)).toEqual(SETTINGS);
  });

  it("모양이 다르면 받지 않는다", () => {
    const cases: unknown[] = [
      null,
      [],
      { ...JSON_SETTINGS, approval_wait_seconds: "90" },
      { ...JSON_SETTINGS, approval_wait_seconds: 90.5 },
      { ...JSON_SETTINGS, approval_wait_choices: ["60"] },
      { ...JSON_SETTINGS, fixed_internal_hosts: undefined },
      { ...JSON_SETTINGS, internal_hosts: [1] },
    ];

    for (const data of cases) {
      expect(parsePermissionSettings(data)).toBeNull();
    }
  });
});

describe("waitOptions", () => {
  it("고를 수 있는 시간을 작은 것부터 보인다", () => {
    expect(waitOptions({ ...SETTINGS, approvalWaitChoices: [120, 60, 90] })).toEqual([60, 90, 120]);
  });

  it("환경변수로 정한 다른 값도 지금 값으로 함께 보인다", () => {
    expect(waitOptions({ ...SETTINGS, approvalWaitSeconds: 45 })).toEqual([45, 60, 90, 120]);
  });
});

describe("findHostProblem", () => {
  it("호스트 이름과 IP는 받는다", () => {
    for (const text of ["nas.local", " NAS.Local ", "192.168.0.20", "fe80::1", "my-printer"]) {
      expect(findHostProblem(text, SETTINGS)).toBeNull();
    }
  });

  it("빈 글, 주소 줄, 포트, 경로를 가린다", () => {
    expect(findHostProblem("   ", SETTINGS)).toBe("empty");
    for (const text of ["http://nas.local", "nas.local:8080", "nas.local/admin", "[fe80::1]", "a b"]) {
      expect(findHostProblem(text, SETTINGS)).toBe("shape");
    }
  });

  it("이미 있는 주소와 환경변수로 허용한 주소는 다시 더하지 않는다", () => {
    expect(findHostProblem("Router.Home", SETTINGS)).toBe("duplicate");
    expect(findHostProblem("localhost", SETTINGS)).toBe("duplicate");
  });

  it("한도까지 찼으면 더하지 않는다", () => {
    const hosts = Array.from({ length: 20 }, (_, index) => `host${index}.home`);

    expect(findHostProblem("one-more.home", { ...SETTINGS, internalHosts: hosts })).toBe("full");
  });
});

describe("주소 더하기와 빼기", () => {
  it("다듬은 주소를 끝에 더하고, 고른 주소만 뺀다", () => {
    expect(withHost(SETTINGS, " NAS.Local ")).toEqual(["router.home", "nas.local"]);
    expect(withoutHost(SETTINGS, "router.home")).toEqual([]);
    // 지금의 설정은 건드리지 않습니다.
    expect(SETTINGS.internalHosts).toEqual(["router.home"]);
  });
});

describe("sanitizePermissionPatch", () => {
  it("아는 항목만 넘긴다", () => {
    expect(sanitizePermissionPatch({ approval_wait_seconds: 60 })).toEqual({
      approval_wait_seconds: 60,
    });
    expect(sanitizePermissionPatch({ internal_hosts: [] })).toEqual({ internal_hosts: [] });
  });

  it("모르는 항목이나 모양이 다른 값이 하나라도 있으면 받지 않는다", () => {
    expect(sanitizePermissionPatch({ approval_wait_seconds: "60" })).toBeNull();
    expect(sanitizePermissionPatch({ internal_hosts: "nas.local" })).toBeNull();
    expect(sanitizePermissionPatch({ approval_wait_seconds: 60, forbidden_list: [] })).toBeNull();
    expect(sanitizePermissionPatch({ ask_before_running: false })).toBeNull();
  });

  it("바꿀 것이 없으면 받지 않는다", () => {
    expect(sanitizePermissionPatch({})).toBeNull();
  });
});
