import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildCurlCommand, evaluateAssertions, findUnresolvedVars,
  parseCurlCommand, parseVarsText, substituteVars,
} from './proxyUtils.js';

test('substituteVars & findUnresolvedVars replace {{var}} placeholders', () => {
  const vars = parseVarsText('baseUrl=https://api.test.local\ntoken=abc123\n# comment');
  assert.equal(substituteVars('{{baseUrl}}/v1/users', vars), 'https://api.test.local/v1/users');
  assert.deepEqual(findUnresolvedVars('{{baseUrl}}/{{missing}}', vars), ['missing']);
});

test('parseCurlCommand & buildCurlCommand round-trip POST JSON request', () => {
  const raw = 'curl -X POST "https://api.example.com/v1/login" -H "Content-Type: application/json" -H "X-Trace: 1" --data-raw \'{"user":"demo"}\'';
  const parsed = parseCurlCommand(raw);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.method, 'POST');
  assert.equal(parsed.url, 'https://api.example.com/v1/login');
  assert.equal(parsed.headers.length, 2);
  assert.equal(parsed.body, '{"user":"demo"}');

  const rebuilt = buildCurlCommand(parsed);
  assert.match(rebuilt, /curl -X POST/);
  assert.match(rebuilt, /X-Trace: 1/);
});

test('evaluateAssertions checks status, latency, body_contains and json_path', () => {
  const res = {
    status_code: 200,
    duration_ms: 120,
    body_text: JSON.stringify({ code: 0, data: { items: [{ id: 42 }] } }),
  };
  const out = evaluateAssertions([
    { id: '1', type: 'status', expected: '200' },
    { id: '2', type: 'latency_lt', expected: '300' },
    { id: '3', type: 'body_contains', expected: '"code":0' },
    { id: '4', type: 'json_path', target: 'data.items[0].id', expected: '42' },
    { id: '5', type: 'status', expected: '201' },
  ], res);
  assert.equal(out[0].pass, true);
  assert.equal(out[1].pass, true);
  assert.equal(out[2].pass, true);
  assert.equal(out[3].pass, true);
  assert.equal(out[4].pass, false);
});
