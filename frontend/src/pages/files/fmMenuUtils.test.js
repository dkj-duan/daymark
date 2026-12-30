import test from 'node:test';
import assert from 'node:assert/strict';
import { buildSendMenuItems, countByKind, withCount } from './fmMenuUtils.js';

test('countByKind skips directories and categorizes files accurately', () => {
  const stats = countByKind([
    { is_dir: true, name: 'folder.json' },
    { is_dir: false, kind: 'image', name: 'a.png' },
    { is_dir: false, kind: 'pdf', name: 'b.pdf' },
    { is_dir: false, kind: 'audio', name: 'c.mp3' },
    { is_dir: false, kind: 'video', name: 'd.mp4' },
    { is_dir: false, kind: 'text', name: 'e.jsonc' },
  ]);
  assert.deepEqual(stats, {
    files: 5,
    img: 1,
    pdfAll: 2,
    audio: 1,
    video: 1,
    json: 1,
  });
});

test('withCount adds quantity suffix only for plural items', () => {
  assert.equal(withCount('发去图片处理', 1, '张'), '发去图片处理');
  assert.equal(withCount('发去图片处理', 3, '张'), '发去图片处理（3 张）');
});

test('buildSendMenuItems emits matching routes only', () => {
  assert.deepEqual(buildSendMenuItems(countByKind([])), []);
  const keys = buildSendMenuItems(countByKind([
    { is_dir: false, kind: 'image', name: 'a.png' },
    { is_dir: false, kind: 'text', name: 'x.jsonl' },
  ])).map((it) => it.key);
  assert.deepEqual(keys, ['to-images', 'to-qr', 'to-json', 'to-pdf', 'to-compare', 'to-lan', 'to-upload']);
});
