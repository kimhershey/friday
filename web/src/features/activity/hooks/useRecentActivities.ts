/**
 * @file useRecentActivities.ts
 * @description 오늘 한 일 가운데 가장 새것 몇 건을 가져오고, 주 화면이 떠 있는 동안 다시 묻는 훅입니다.
 * @module features/activity/hooks/useRecentActivities
 */

"use client";

import { useEffect, useState } from "react";

import { requestRecentActivities } from "@/features/activity/services/activityClient";
import type { Activity } from "@/features/activity/types/activity";

/** 다시 묻는 간격(ms). 방금 한 일이 판에 보이게 합니다. */
const REFRESH_MS = 5000;

export type RecentActivitiesView = {
  /** 오늘의 가장 새 기록. 첫 답이 오기 전에는 null */
  items: readonly Activity[] | null;
  /** 가져오지 못했는지. 앞서 가져온 기록은 그대로 둡니다. */
  hasFailed: boolean;
};

/**
 * 최근 수행 판에 보일 기록을 돌려줍니다.
 * @returns {RecentActivitiesView} 기록과 실패 여부
 */
export function useRecentActivities(): RecentActivitiesView {
  const [items, setItems] = useState<readonly Activity[] | null>(null);
  const [hasFailed, setHasFailed] = useState(false);

  // 처음 한 번 가져오고, 떠 있는 동안 다시 묻습니다.
  useEffect(() => {
    let isCurrent = true;

    const load = async (): Promise<void> => {
      const result = await requestRecentActivities();
      if (!isCurrent) {
        return;
      }
      if (!result.ok) {
        setHasFailed(true);
        return;
      }
      setHasFailed(false);
      setItems(result.value.items);
    };

    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      isCurrent = false;
      window.clearInterval(timer);
    };
  }, []);

  return { items, hasFailed };
}
