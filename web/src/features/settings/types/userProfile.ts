/**
 * @file userProfile.ts
 * @description 사용자 정보(프라이데이가 사용자를 부르는 이름)의 모양입니다.
 * @module features/settings/types/userProfile
 *
 * 낱말과 한도는 백엔드(backend/app/schemas/user_profile.py)와 같습니다.
 */

/** 부르는 이름의 최대 글자 수. */
export const CALL_NAME_MAX_LENGTH = 20;

export type UserProfile = {
  /** 프라이데이가 사용자를 부르는 이름. 정하지 않았으면 빈 글 */
  callName: string;
};
