/**
 * @file ActivityFilters.tsx
 * @description 활동 기록 창의 거르기 줄 — 찾는 말, 기간, 결과, 승인, 등급을 고릅니다(시안 WActivity).
 * @module features/activity/components/activity-filters/ActivityFilters
 */

"use client";

import type { ReactNode } from "react";

import { MAX_SEARCH_CHARACTERS } from "@/features/activity/lib/activityQuery";
import {
  ACTIVITY_PERIODS,
  APPROVAL_FILTERS,
  GRADE_FILTERS,
  RESULT_FILTERS,
  type ActivityFilters as Filters,
  type ActivityPeriod,
  type ApprovalFilter,
  type GradeFilter,
  type ResultFilter,
} from "@/features/activity/types/activity";
import { useLocale } from "@/i18n/useLocale";

import styles from "./ActivityFilters.module.css";

type ActivityFiltersProps = {
  /** 지금 거르는 조건 */
  filters: Filters;
  /** 조건의 일부를 바꿉니다. */
  onChange: (patch: Partial<Filters>) => void;
};

type ChoiceProps<T extends string> = {
  /** 고르는 것의 이름(화면 낭독용) */
  label: string;
  /** 고를 수 있는 값 */
  options: readonly T[];
  /** 값마다의 이름 */
  names: Readonly<Record<T, string>>;
  value: T;
  onChange: (value: T) => void;
  /** 남는 폭을 나눠 가질지 */
  isWide?: boolean;
};

/**
 * 정해진 값 가운데 하나를 고르는 상자를 그립니다.
 * @param {ChoiceProps<T>} props - 이름, 값의 목록, 고른 값, 바꾸는 함수
 * @returns {ReactNode} 고르는 상자
 */
function Choice<T extends string>({
  label,
  options,
  names,
  value,
  onChange,
  isWide = false,
}: ChoiceProps<T>): ReactNode {
  const className = isWide ? `${styles.select} ${styles.wide}` : styles.select;
  /** 고른 글을 아는 값으로 바꿔 알립니다. */
  const handleChange = (selected: string): void => {
    const found = options.find((option) => option === selected);
    if (found !== undefined) {
      onChange(found);
    }
  };

  return (
    <select
      className={className}
      aria-label={label}
      value={value}
      onChange={(event) => handleChange(event.target.value)}
    >
      {options.map((option) => (
        <option key={option} value={option}>
          {names[option]}
        </option>
      ))}
    </select>
  );
}

/**
 * 거르기 줄을 그립니다. 기간 지정을 고르면 날짜를 넣는 줄이 더 보입니다.
 * @param {ActivityFiltersProps} props - 조건과 바꾸는 함수
 * @returns {ReactNode} 거르기 줄
 */
export function ActivityFilters({ filters, onChange }: ActivityFiltersProps): ReactNode {
  const { strings } = useLocale();
  const labels = strings.activity;

  return (
    <div>
      <div className={styles.row}>
        <input
          className={styles.search}
          type="search"
          value={filters.text}
          maxLength={MAX_SEARCH_CHARACTERS}
          placeholder={labels.searchLabel}
          aria-label={labels.searchLabel}
          onChange={(event) => onChange({ text: event.target.value })}
        />
        <Choice<ActivityPeriod>
          label={labels.periodLabel}
          options={ACTIVITY_PERIODS}
          names={labels.periods}
          value={filters.period}
          onChange={(period) => onChange({ period })}
        />
      </div>

      {filters.period === "custom" && (
        <div className={styles.row}>
          <label className={styles.dateField}>
            <span className={styles.dateLabel}>{labels.fromDateLabel}</span>
            <input
              className={styles.date}
              type="date"
              value={filters.fromDate}
              max={filters.toDate === "" ? undefined : filters.toDate}
              onChange={(event) => onChange({ fromDate: event.target.value })}
            />
          </label>
          <label className={styles.dateField}>
            <span className={styles.dateLabel}>{labels.toDateLabel}</span>
            <input
              className={styles.date}
              type="date"
              value={filters.toDate}
              min={filters.fromDate === "" ? undefined : filters.fromDate}
              onChange={(event) => onChange({ toDate: event.target.value })}
            />
          </label>
        </div>
      )}

      <div className={styles.row}>
        <Choice<ResultFilter>
          label={labels.resultLabel}
          options={RESULT_FILTERS}
          names={labels.results}
          value={filters.result}
          onChange={(result) => onChange({ result })}
          isWide
        />
        <Choice<ApprovalFilter>
          label={labels.approvalLabel}
          options={APPROVAL_FILTERS}
          names={labels.approvals}
          value={filters.approval}
          onChange={(approval) => onChange({ approval })}
          isWide
        />
        <Choice<GradeFilter>
          label={labels.gradeLabel}
          options={GRADE_FILTERS}
          names={labels.grades}
          value={filters.grade}
          onChange={(grade) => onChange({ grade })}
          isWide
        />
      </div>
    </div>
  );
}
