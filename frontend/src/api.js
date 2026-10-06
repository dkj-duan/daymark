/* 极简 fetch 封装：JSON 进出，401 统一触发登录 */

let onUnauthorized = null;

export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

export async function api(method, path, body, opts = {}) {
  const res = await fetch(path, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal: opts.signal,   // 长轮询可被 abort（如新会话加入时踢醒立即重发）
  });
  if (res.status === 401 && path !== '/api/login') {
    onUnauthorized?.();
    throw new Error('需要登录');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}
