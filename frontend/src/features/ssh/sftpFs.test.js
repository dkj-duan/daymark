import test from 'node:test';
import assert from 'node:assert/strict';
import { looksLikePath, pathSegments, resolveRemoteAddress, sortRemoteFiles, visitDirectory } from './sftpFs.js';
import { prepareExcerpt, reviewQuestion } from './fileReview.js';

test('目录历史支持回退、前进、分支、刷新去重和长度限制', () => {
  const home = visitDirectory(undefined, '/home');
  const logs = visitDirectory(home, '/logs');
  const back = visitDirectory(logs, '/home', -1);
  assert.equal(visitDirectory(back, '/home'), back);
  assert.deepEqual(visitDirectory(back, '/logs', 1), logs);
  assert.deepEqual(visitDirectory(back, '/etc').paths, ['/home', '/etc']);
  let history = home;
  for (let i = 0; i < 100; i++) history = visitDirectory(history, '/' + i);
  assert.equal(history.index, 49);
  assert.equal(history.paths[0], '/50');
});

test('路径导航保留目录空格和中文', () => {
  assert.deepEqual(pathSegments('/目录/日志 1/').map(p => p.path), ['/', '/目录', '/目录/日志 1']);
  assert.deepEqual(pathSegments('/'), [{ name: '/', path: '/' }]);
});

test('文件预览遮盖常见凭据并拒绝私钥文本', () => {
  const text = prepareExcerpt('export API_KEY=abc\nDB_PASSWORD: foo\nAuthorization: Bearer 123\nport=7000');
  assert.doesNotMatch(text, /abc|foo|123/);
  assert.match(text, /port=7000/);
  assert.throws(() => prepareExcerpt('-----BEGIN OPENSSH PRIVATE KEY-----'), /私钥/);
  assert.match(reviewQuestion('/var/log/messages'), /日志/);
  assert.match(reviewQuestion('/srv/app.conf'), /配置/);
});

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
