import test from 'node:test';
import assert from 'node:assert/strict';
import {
  detectSelectionTarget,
  envMeta,
  extractSnipVars,
  isProdEnv,
  nextReconnectDelay,
  renderSnipVars,
} from './sshEnv.js';

test('envMeta and isProdEnv handle known and unknown tags', () => {
  assert.equal(envMeta('prod').short, '生产');
  assert.equal(isProdEnv('prod'), true);
  assert.equal(isProdEnv('dev'), false);
  assert.equal(envMeta('weird').value, '');
});

test('extractSnipVars and renderSnipVars support deduplicated template vars', () => {
  const cmd = 'systemctl status {{service}} && journalctl -u {{service}} -n {{lines}}';
  assert.deepEqual(extractSnipVars(cmd), ['service', 'lines']);
  assert.equal(
    renderSnipVars(cmd, { service: 'nginx', lines: '50' }),
    'systemctl status nginx && journalctl -u nginx -n 50',
  );
  assert.deepEqual(extractSnipVars('ls -la'), []);
});

test('detectSelectionTarget identifies URL, IPv4, POSIX path and port', () => {
  assert.deepEqual(detectSelectionTarget('https://example.com/a'), { kind: 'url', value: 'https://example.com/a' });
  assert.deepEqual(detectSelectionTarget('192.168.1.10'), { kind: 'ip', value: '192.168.1.10' });
  assert.deepEqual(detectSelectionTarget('/etc/nginx/nginx.conf'), { kind: 'path', value: '/etc/nginx/nginx.conf' });
  assert.deepEqual(detectSelectionTarget(':8080'), { kind: 'port', value: '8080' });
  assert.equal(detectSelectionTarget('line1\nline2'), null);
  assert.equal(detectSelectionTarget('99999'), null);
});

test('nextReconnectDelay backs off exponentially with cap', () => {
  assert.equal(nextReconnectDelay(0), 3);
  assert.equal(nextReconnectDelay(1), 6);
  assert.equal(nextReconnectDelay(2), 12);
  assert.equal(nextReconnectDelay(3), 24);
  assert.equal(nextReconnectDelay(6), 30);
});
