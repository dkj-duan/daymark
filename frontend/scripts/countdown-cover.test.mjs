import test from 'node:test';
import assert from 'node:assert/strict';
import { readCover, saveCountdown } from '../src/features/countdown/cover.js';

test('选图后返回本地预览地址，读取失败时提示重新选择', async (t) => {
  const original = globalThis.FileReader;
  t.after(() => {
    if (original) globalThis.FileReader = original;
    else delete globalThis.FileReader;
  });
  globalThis.FileReader = class {
    readAsDataURL(file) {
      if (file.failed) return this.onerror();
      this.result = 'data:image/gif;base64,R0lGODlh';
      this.onload();
    }
  };
  const file = { type: 'image/gif', size: 20_000_000 };
  assert.equal(await readCover(file), 'data:image/gif;base64,R0lGODlh');
  await assert.rejects(readCover({ ...file, failed: true }), /重新选择/);
});

test('封面超限、空文件和不支持的格式在读入前拒绝', async () => {
  await assert.rejects(readCover({ size: 20_000_001, type: 'image/png' }), /20 MB/);
  await assert.rejects(readCover({ size: 0, type: 'image/png' }), /PNG/);
  await assert.rejects(readCover({ size: 1, type: 'image/svg+xml' }), /PNG/);
});

test('新建后封面上传失败，保留 uid，重试不会重复创建日子', async () => {
  const calls = [];
  const payload = { title: '纪念日' };
  const editor = { pendingCover: 'data:image/png;base64,abc' };
  const request = async (method, path, body) => {
    calls.push([method, path, body]);
    if (calls.length === 2) throw new Error('上传中断');
    return { item: { uid: 'item-123' } };
  };
  const first = await saveCountdown(request, editor, payload);
  assert.equal(first.coverError, '上传中断');
  const second = await saveCountdown(request, { ...editor, uid: first.item.uid }, payload);
  assert.equal(second.coverError, undefined);
  const upload = ['POST', '/api/countdowns/item-123/cover', { image: editor.pendingCover }];
  assert.deepEqual(calls, [
    ['POST', '/api/countdowns', payload], upload,
    ['PUT', '/api/countdowns/item-123', payload], upload,
  ]);
});

test('修改标题保留原封面，明确移除时才删除已有封面', async () => {
  const calls = [];
  const item = { uid: 'item-123', cover_url: '/cover?v=abc' };
  const request = async (method, path) => { calls.push([method, path]); return { item }; };
  await saveCountdown(request, item, { title: '新标题' });
  await saveCountdown(request, { ...item, pendingCover: '' }, {});
  await saveCountdown(request, { ...item, cover_url: '', pendingCover: '' }, {});
  assert.deepEqual(calls.map(([method]) => method), ['PUT', 'PUT', 'DELETE', 'PUT']);
  assert.equal(calls[2][1], '/api/countdowns/item-123/cover');
});
