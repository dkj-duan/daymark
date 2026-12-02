import test from 'node:test';
import assert from 'node:assert/strict';
import { looksLikePath, resolveRemoteAddress, sortRemoteFiles } from './sftpFs.js';

const files = [
  { name: 'log10', size: 10, mtime: 21 },
  { name: 'log2', size: 20, mtime: 10 },
  { name: 'folder', is_dir: true, size: 0, mtime: 30 },
  { name: 'config', size: 20, mtime: 21 },
];
const names = (entries) => entries.map(({ name }) => name);

test('SFTP 排序保留目录优先、自然文件名顺序和同值顺序', () => {
  assert.deepEqual(names(sortRemoteFiles(files, 'name', 1)), ['folder', 'config', 'log2', 'log10']);
  assert.deepEqual(names(sortRemoteFiles(files, 'size', -1)), ['folder', 'config', 'log2', 'log10']);
  assert.deepEqual(names(sortRemoteFiles(files, 'time', 1)), ['folder', 'log2', 'config', 'log10']);
  assert.deepEqual(names(files), ['log10', 'log2', 'folder', 'config']);
});

test('远端地址支持当前目录相对跳转、绝对路径和主目录', () => {
  assert.equal(resolveRemoteAddress('logs/error/', '/var'), '/var/logs/error');
  assert.equal(resolveRemoteAddress('../etc', '/var'), '/var/../etc');
  assert.equal(resolveRemoteAddress('/run/', '/var'), '/run');
  assert.equal(resolveRemoteAddress('~/logs', '/var'), './logs');
  assert.equal(looksLikePath('error.log'), false);
  assert.equal(looksLikePath('..'), true);
});
