// AI生成
/* ============================================================
 * LedgerArk · 认证状态管理
 * ------------------------------------------------------------
 * JWT token 的存取与用户信息缓存。
 * token 持久化在 localStorage，刷新页面不丢失。
 * ============================================================ */
'use strict';

const KEY_TOKEN = 'ledger_token';
const KEY_USER = 'ledger_user';

export function getToken() {
  return localStorage.getItem(KEY_TOKEN);
}

export function getUser() {
  const raw = localStorage.getItem(KEY_USER);
  if (!raw) return null;
  try { return JSON.parse(raw); } catch { return null; }
}

export function setAuth(token, user) {
  localStorage.setItem(KEY_TOKEN, token);
  localStorage.setItem(KEY_USER, JSON.stringify(user));
}

export function clearAuth() {
  localStorage.removeItem(KEY_TOKEN);
  localStorage.removeItem(KEY_USER);
}

export function isLoggedIn() {
  return !!getToken();
}
