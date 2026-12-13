/**
 * @file clipboardClient.ts
 * @description 글을 클립보드에 넣습니다.
 * @module features/chat/services/clipboardClient
 */

/**
 * 글을 클립보드에 넣습니다.
 * @param {string} text - 넣을 글
 * @returns {Promise<boolean>} 넣었으면 true, 브라우저가 막았거나 쓸 수 없으면 false
 */
export async function copyText(text: string): Promise<boolean> {
  const hasClipboard = typeof navigator !== "undefined" && navigator.clipboard !== undefined;
  if (!hasClipboard) {
    return false;
  }
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
