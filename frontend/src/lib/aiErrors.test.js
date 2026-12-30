import test from 'node:test';
import assert from 'node:assert/strict';
import { parseAiError } from './aiErrors.js';

test('parseAiError translates raw Kimi 429 RPM JSON cleanly', () => {
  const raw = 'AI 出错：HTTP 429: {"error":{"message":"Your account org-x request reached organization (kimi-k3.2-flash) RPM rate limit, limit: 3","type":"rate_limit_error"}}';
  const res = parseAiError(raw);
  assert.match(res.summary, /限流/);
  assert.match(res.summary, /3 次/);
  assert.equal(res.detail, raw);
});

test('parseAiError handles quota exhaustion and 401/404/503', () => {
  assert.match(parseAiError('HTTP 429: {"error":"insufficient_quota"}').summary, /额度或余额不足/);
  assert.match(parseAiError('HTTP 401: Unauthorized').summary, /API Key/);
  assert.match(parseAiError('HTTP 404: model not found').summary, /模型不存在/);
  assert.match(parseAiError('HTTP 503: Service Unavailable').summary, /暂时繁忙/);
});

test('parseAiError passes through already-friendly Chinese error without duplicate detail', () => {
  const msg = '请求过于频繁，触发限流（当前每分钟上限 3 次）（HTTP 429）：请稍候 1 分钟再试';
  const res = parseAiError(msg);
  assert.equal(res.summary, msg);
  assert.equal(res.detail, '');
});

test('parseAiError handles plain non-HTTP message', () => {
  const res = parseAiError('发生未知异常');
  assert.equal(res.summary, '发生未知异常');
  assert.equal(res.detail, '');
});
