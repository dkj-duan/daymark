import assert from 'node:assert/strict';
import test from 'node:test';
import { ancestors, isTreeView, processIndex, processRows } from '../src/features/ports/processModel.js';

const options = { query: '', filter: 'all', sort: null };
const data = [
  { pid: 10, name: 'app', gui: true, depth: 0, tree_parent: 0, mem_mb: 10 },
  { pid: 11, name: 'worker', depth: 1, tree_parent: 10, mem_mb: 8 },
  { pid: 12, name: 'server', depth: 2, tree_parent: 11, mem_mb: 50, listen_ports: [8080], conns: 7 },
  { pid: 13, name: 'worker', depth: 1, tree_parent: 10, mem_mb: 7 },
  { pid: 20, name: 'browser', depth: 0, tree_parent: 0, mem_mb: 40 },
].map((r) => ({ key: r.pid + ':a', listen_ports: [], ...r }));
const ids = (settings, expanded = []) => processRows(data, { ...options, ...settings }, new Set(expanded)).map((r) => r.pid);

test('逐层展开，折叠父级隐藏所有后代且不影响兄弟节点', () => {
  assert.deepEqual(ids({}), [10, 20]);
  assert.deepEqual(ids({}, ['10:a']), [10, 11, 13, 20]);
  assert.deepEqual(ids({}, ['10:a', '11:a']), [10, 11, 12, 13, 20]);
  assert.deepEqual(ids({}, ['11:a']), [10, 20]);
  assert.deepEqual(ids({}, ['10:reused']), [10, 20]);
});

test('定位深层进程可找回完整父链并区分直接子进程', () => {
  const { children, byPid } = processIndex(data);
  assert.deepEqual(ancestors(data[2], byPid).map((r) => r.pid), [10, 11]);
  assert.deepEqual(children.get(10).map((r) => r.pid), [11, 13]);
  assert.deepEqual(ancestors(data[0], byPid), []);
});

test('资源排序和搜索覆盖折叠分支，且不更改原树', () => {
  assert.deepEqual(ids({ query: 'PID:12 server port:8080' }), [12]);
  assert.deepEqual(ids({ filter: 'listen' }), [12]);
  assert.deepEqual(ids({ filter: 'gui' }), [10]);
  assert.deepEqual(ids({ filter: 'net' }), [12]);
  assert.deepEqual(ids({ sort: { field: 'mem_mb', desc: true } }), [12, 20, 10, 11, 13]);
  assert.deepEqual(ids({ sort: { field: 'pid', desc: false } }), [10, 11, 12, 13, 20]);
  assert.equal(isTreeView(options), true);
  assert.deepEqual(data.map((r) => r.pid), [10, 11, 12, 13, 20]);
});
