/* 极简 fetch 封装：JSON 进出；401 先辨别是会话门还是业务语义再触发登录 */

let onUnauthorized = null;

export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

/**
 * 会话门是否真的要求登录。401 有两种来源：应用自身的访问密码门
 * （/api/session 会报 auth_required），以及业务错误（如 SSH 认证失败），
 * 后者不应弹登录页——以 /api/session 的裁决为准。
 */
async function sessionNeedsLogin() {
  try {
    const s = await fetch('/api/session').then((r) => r.json());
    return !!(s.auth_required && !s.authed);
  } catch {
    return true;   // 查不到会话按需登录处理，宁可多弹一次
  }
}

export async function api(method, path, body, opts = {}) {
  const res = await fetch(path, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal: opts.signal,   // 长轮询可被 abort（如新会话加入时踢醒立即重发）
    keepalive: opts.keepalive,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== '/api/login') {
    if (await sessionNeedsLogin()) onUnauthorized?.();
    throw new Error(data.error || '需要登录');
  }
  if (!res.ok) {
    const err = new Error(data.error || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}
