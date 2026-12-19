import assert from 'node:assert/strict';
import { test } from 'node:test';
import { describe, expiryText, hostOf, renewalPlan, visibleRows } from '../src/features/sites/model.js';

const site = { id: 1, type: 'http', name: 'Demo', target: 'https://example.com', state: 'up', active: true };

test('failure confirmation and pause take precedence over last success', () => {
  assert.equal(describe({ ...site, state: 'stale', fails: 1 }).state, 'stale');
  assert.equal(describe({ ...site, state: 'stale' }).problem, true);
  assert.equal(describe({ ...site, fails: 1 }).state, 'retrying');
  assert.equal(describe({ ...site, state: 'down', fails: 3 }).state, 'down');
  assert.equal(describe({ ...site, active: false, fails: 1 }).state, 'paused');
  assert.equal(describe({ ...site, state: 'pending' }).state, 'pending');
  const rows = [site, { ...site, id: 2, state: 'down' }].map(describe);
  assert.equal(visibleRows(rows, 'health', 'all', '')[0].m.id, 2);
});

test('direct TLS ports participate in certificate monitoring', () => {
  const port = { ...site, type: 'tcp', target: 'db.example.com:443', config: { tls: true } };
  assert.equal(describe(port).tls, true);
  assert.equal(describe({ ...port, config: {} }).tls, false);
  assert.equal(describe({ ...port, cert: { days: 5 } }).due, true);
});

test('asset list separates unchecked and expired records, honors reminder thresholds', () => {
  const rows = [site,
    { ...site, id: 2, type: 'tcp' },
    { ...site, id: 3, cert: { days: 12, expire_at: 123 }, config: { warn_days: 7 } },
    { ...site, id: 4, type: 'domain', domain: { days: 0, expire_at: 100, registrar: 'Registry' } },
    { ...site, id: 5, cert: { days: 2, expire_at: 102, stale: true } },
  ].map(describe);
  const ids = (filter, query = '') => visibleRows(rows, 'expiry', filter, query).map(r => r.m.id);
  assert.deepEqual(ids('all'), [4, 5, 3, 1]);
  assert.deepEqual(ids('due'), [4, 5]);
  assert.deepEqual(ids('unknown'), [5, 1]);
  assert.deepEqual(ids('all', 'REGISTRY'), [4]);
  assert.equal(expiryText(0.1), '不足 1 天');
  assert.equal(expiryText(0), '已过期');
  assert.equal(describe({ ...site, tls_error_host: 'example.com' }).label, '校验失败');
  assert.equal(describe({ ...site, config: { ignore_tls: true } }).label, '校验已关');
});

test('only validated certificate names and service allowlist enter remote instructions', () => {
  for (const name of ['', 'foo/bar', '../x', '-d', 'x\n', 'a%b', 'a;b', 'a b', 'a$()', 'a|b', "foo'bar", 'x'.repeat(161)]) {
    assert.equal(renewalPlan(name, 'nginx'), null);
  }
  assert.equal(renewalPlan('example.com', 'constructor'), null);
  assert.equal(hostOf('https://example.com:4443/path?q=1'), 'example.com');
  for (const server of ['nginx', 'apache2', 'httpd']) {
    const plan = renewalPlan('example.com-0001', server);
    assert.match(plan.dryRun, /--cert-name example\.com-0001 --dry-run$/);
    assert.ok(plan.deploy.includes('&& systemctl reload ' + server));
    assert.ok(plan.deploy.includes('RENEWED_LINEAGE'));
    assert.match(plan.cron, /root certbot renew --cert-name example\.com-0001/);
    assert.ok(!plan.cron.includes('force-renewal'));
  }
});
