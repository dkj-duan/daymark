import { test } from 'node:test';
import assert from 'node:assert/strict';
import { hostRows, initialLayout, sessionTitle, workspace } from '../src/features/ssh/workspace.js';

const sessions = [
  { id: 'a', host_key: 'h1', label: 'dev' },
  { id: 'b', host_key: 'h1', label: 'dev' },
  { id: 'c', host_key: 'h2', label: 'demo' },
];
const selected = workspace(initialLayout, { type: 'select', id: 'a' });
const pair = workspace(selected, { type: 'split', id: 'b', direction: 'columns' });

test('分屏按会话 ID 选择，切换第三个标签仅替换当前格', () => {
  const right = workspace(pair, { type: 'select', id: 'b' });
  assert.deepEqual(right.panes, ['a', 'b']);
  assert.deepEqual(workspace(right, { type: 'select', id: 'c' }).panes, ['a', 'c']);
  assert.deepEqual(workspace(pair, { type: 'select', id: 'c' }).panes, ['c', 'b']);
  assert.equal(workspace(selected, { type: 'split', id: 'a' }), selected);
});

test('放大、换位和退出分屏不影响正在输入的目标', () => {
  const zoom = workspace(pair, { type: 'zoom' });
  assert.equal(zoom.zoom, true);
  const swapped = workspace(zoom, { type: 'swap' });
  assert.deepEqual(swapped.panes, ['b', 'a']);
  assert.equal(swapped.active, 'a');
  assert.equal(swapped.zoom, false);
  const rotated = workspace(swapped, { type: 'rotate' });
  assert.equal(rotated.direction, 'rows');
  assert.deepEqual(workspace(rotated, { type: 'single' }), selected);
});

test('关闭当前窗格激活另一格，关闭后台会话不改布局', () => {
  assert.equal(workspace(pair, { type: 'drop', id: 'c', next: 'b' }), pair);
  assert.equal(workspace(pair, { type: 'drop', id: 'a', next: 'c' }).active, 'b');
  assert.deepEqual(workspace(pair, { type: 'drop', id: 'b' }), selected);
  assert.equal(workspace(selected, { type: 'drop', id: 'a', next: '' }).active, '');
});

test('恢复布局时检查存活会话，并保留恢复期间用户新建的会话', () => {
  const restore = saved => workspace(initialLayout, { type: 'restore', ids: ['a', 'b'], saved });
  assert.deepEqual(restore(pair), pair);
  assert.deepEqual(restore({ ...pair, panes: ['a', 'gone'] }), selected);
  assert.deepEqual(restore({ ...pair, panes: ['a', 'a'] }), selected);
  assert.deepEqual(restore({ ...pair, active: 'gone' }), selected);
  assert.deepEqual(workspace(selected, { type: 'restore', ids: ['c'], saved: pair }), selected);
});

test('同主机多会话显示独立序号和别名', () => {
  assert.equal(sessionTitle(sessions[1], sessions), 'dev · 2');
  assert.equal(sessionTitle({ ...sessions[1], alias: '日志' }, sessions), '日志');
  assert.equal(sessionTitle(sessions[2], sessions), 'demo');
});

test('主机库按已连接、收藏、分组和地址组合筛选，不修改输入顺序', () => {
  const hosts = [
    { id: 1, name: 'demo 2', host: 'a.test', username: 'dev', port: 22, group_name: '开发', last_connected_at: 15 },
    { id: 2, name: 'demo 10', host: 'a.test', username: 'ops', port: 2200, last_connected_at: 20 },
    { id: 3, name: 'demo 1', host: 'b.test', username: 'ops', port: 22 },
  ];
  const ids = (filter, q = '', sort = 'recent') =>
    hostRows(hosts, sessions, [3], filter, q, sort).map(h => h.id);
  assert.deepEqual(ids('connected'), [2, 1]);
  assert.deepEqual(ids('all', 'DEV@a.test 开发'), [1]);
  assert.deepEqual(ids('group:未分组', 'ops 2200'), [2]);
  assert.deepEqual(ids('favorites'), [3]);
  assert.deepEqual(ids('all', '', 'name'), [3, 1, 2]);
  assert.deepEqual(hosts.map(h => h.id), [1, 2, 3]);
});
