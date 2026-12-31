import test from 'node:test';
import assert from 'node:assert/strict';
import { readRepo, REPOS_API } from '../src/features/trending/repoWorkspace.js';

function stalledFetch(_path, { signal }) {
  return new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason), { once: true });
  });
}

test('仓库读取总等待上限为 10 秒，提示检查网络并重试', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const mock = t.mock.method(globalThis, 'fetch', stalledFetch);
  const result = readRepo(REPOS_API);
  t.mock.timers.tick(9999);
  assert.equal(mock.mock.calls[0].arguments[1].signal.aborted, false);
  t.mock.timers.tick(1);
  await assert.rejects(result, /超时.*10 秒.*重试/);
  assert.equal(mock.mock.callCount(), 1);
});

test('切换栏目主动取消不会显示超时提示，手动重试使用新请求', async (t) => {
  const controller = new AbortController();
  const mock = t.mock.method(globalThis, 'fetch', stalledFetch);
  const result = readRepo(REPOS_API, controller.signal);
  controller.abort();
  await assert.rejects(result, { name: 'AbortError' });
  mock.mock.mockImplementation(async () => Response.json({ items: [] }));
  assert.deepEqual(await readRepo(REPOS_API), { items: [] });
});
