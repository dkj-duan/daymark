import assert from 'node:assert/strict';
import test from 'node:test';
import { address, diffSnapshot, matchesQuery, sortRows } from '../src/features/ports/model.js';

const v4 = { proto: 'tcp', addr: '0.0.0.0', pid: 42, port: 3000, name: 'Node.exe', key: 'a' };
const v6 = { ...v4, addr: '::', key: 'b' };
const udp = { ...v4, proto: 'udp', key: 'c' };
const snap = (...ports) => ({ ports, at: 18000 });
const watches = new Set(['tcp:3000', 'udp:3000']);

test('端口精确匹配，组合范围、进程名、协议和 PID', () => {
  assert.equal(matchesQuery(v4, '300'), false);
  assert.equal(matchesQuery(v4, '3000'), true);
  assert.equal(matchesQuery(v4, '3000-3999 PID:42 TCP node'), true);
  assert.equal(matchesQuery(udp, '3000 tcp'), false);
  assert.equal(matchesQuery(udp, 'pid:4'), false);
  assert.equal(matchesQuery(v6, '[::]:3000'), true);
  assert.equal(address({ ...v6, addr: 'fe80::2%10' }), '[fe80::2%10]:3000');
});

test('数字排序保留原快照', () => {
  const rows = [v4, { ...udp, port: 80 }];
  assert.equal(sortRows(rows, 'port', false)[0].port, 80);
  assert.equal(rows[0].port, 3000);
  assert.equal(sortRows(rows, 'port', true)[0].port, 3000);
});

test('首帧、重排及进程名解析变化不触发变更', () => {
  const none = { alerts: [], events: [] };
  assert.deepEqual(diffSnapshot(null, snap(v4), watches), none);
  assert.deepEqual(diffSnapshot(snap(v4, udp), snap(udp, { ...v4, name: 'PID 42' }), watches), none);
});

test('双栈仅移除一个端点不提醒释放，TCP 与 UDP 独立', () => {
  const first = diffSnapshot(snap(v4, v6, udp), snap(v6, udp), watches);
  assert.deepEqual(first.alerts, []);
  assert.deepEqual(first.events, [{ added: false, row: v4, at: 18000 }]);
  assert.deepEqual(diffSnapshot(snap(v6, udp), snap(udp), watches).alerts,
    [{ key: 'tcp:3000', added: false }]);
  assert.deepEqual(diffSnapshot(snap(), snap(v4, v6), watches).alerts,
    [{ key: 'tcp:3000', added: true }]);
});

test('端口被新 PID 接管时记录新旧进程，避免误报释放', () => {
  const changes = diffSnapshot(snap(v4), snap({ ...v4, pid: 73, key: 'd' }), watches);
  assert.deepEqual(changes.events.map((e) => [e.row.pid, e.added]), [[73, true], [42, false]]);
  assert.deepEqual(changes.alerts, []);
});
